import json
import uuid
from functools import lru_cache
from pathlib import Path
from typing import Optional
import yaml

from engine.session_store import (
    add_narration_feedback,
    coerce_session_world_slug,
    delete_legacy_json_file,
    delete_session as db_delete_session,
    import_legacy_json_files,
    list_sessions_meta,
    load_legacy_json_file,
    load_session as db_load_session,
    persist_session,
    recent_bad_feedback_notes,
    recent_good_feedback_excerpts,
)
from engine.memory_store import (
    get_entity_id_by_name, get_entity_ids_by_names, get_active_attributes,
    get_active_attributes_bulk, get_world_time, get_active_relations, get_entity_voice, get_entity_memos
)

from engine.inventory import ensure_state_inventory, format_inventory_for_prompt

from engine.agenda_manager import get_active_agendas


BASE = Path(__file__).parent.parent

# Bumped when user-message layout changes (diagnostics / cache behavior).
ENGINE_USER_PROMPT_FORMAT = "2026.06"

# Presets reduce prompt/output size for free-tier API limits. Override any key in
# config system_runtime.token_economy (merged on top of the chosen preset).
TOKEN_ECONOMY_PRESETS = {
    "off": {},
    "moderate": {
        "compact_narration_system": True,
        "max_history_turns": 3,
        "memory_context_max_tokens": 300,
        "memory_top_k": 5,
        "rag_top_k": 3,
        "rag_max_chars": 1200,
        "dialogue_bank_top_k": 1,
        "dialogue_bank_max_chars": 600,
        "world_rules_max_chars": 8000,
        "technique_text_max_chars": 400,
        "max_state_chars": 2000,
        "narration_max_tokens": 768,
        "decision_max_tokens": 512,
    },
    "aggressive": {
        "skip_validation_llm": True,
        "compact_narration_system": True,
        "skip_narration_few_shot": True,
        "always_pruned_character_profiles": True,
        "max_history_turns": 2,
        "rag_top_k": 2,
        "rag_max_chars": 800,
        "dialogue_bank_top_k": 0,
        "dialogue_bank_max_chars": 0,
        "world_rules_max_chars": 5000,
        "technique_text_max_chars": 280,
        "narration_max_tokens": 640,
        "decision_max_tokens": 384,
    },
}


def resolve_token_economy(config: dict, init_preset: Optional[str] = None) -> dict:
    """
    Merge preset + config overrides. init_preset (from UI /api/init) wins over config preset.
    """
    raw = (config.get("system_runtime") or {}).get("token_economy") or {}
    if init_preset is not None and str(init_preset).strip():
        preset_name = str(init_preset).strip().lower()
    else:
        preset_name = str(raw.get("preset") or "off").strip().lower()
    merged: dict = {"preset": preset_name}
    bundle = TOKEN_ECONOMY_PRESETS.get(preset_name) or TOKEN_ECONOMY_PRESETS["off"]
    merged.update(bundle)
    for k, v in raw.items():
        if k == "preset":
            continue
        if v is not None:
            merged[k] = v
    return merged


@lru_cache(maxsize=1)
def _load_prompt_library():
    lib_path = Path(__file__).parent / "prompts" / "library.yaml"
    with open(lib_path, "r", encoding="utf-8") as f:
        return yaml.safe_load(f)


def _output_contract_narration() -> str:
    return """<output_contract>
You MUST respond using this exact XML schema and no additional wrapper text:

<analysis>
- Intent: (what the player aimed to do)
- Abilities/techniques involved: (none, or names from context only)
- NPC beat plan: (who does or says what — must follow <resolved_npc_actions> when present)
</analysis>

<narration>
Write only scene results and NPC reactions according to active protocol. Never put words in the player character's mouth; they already spoke in <user_action>.
Props and weapons must match each NPC's **Inventory** and **Appearance** in <active_entities> — if <history> mentions gear that contradicts them, ignore the history and follow Inventory + Appearance.
</narration>
</output_contract>"""


def _compile_system_prompt_dual(tier: str, user_char: str) -> str:
    """Full dual-protocol system text (stable prefix; only active_protocol toggles)."""
    lib = _load_prompt_library()
    kernel = lib["kernel"]["content"].replace("{user_character}", user_char)
    style = lib["style"]["content"]
    combat = lib["combat"]["content"]
    social = lib["social"]["content"]
    active = "social" if tier == "tier3" else "combat"
    oc = _output_contract_narration().replace(
        "according to active protocol.",
        "according to ACTIVE_PROTOCOL below.",
    )
    return f"""{kernel}
<protocols_reference>
Both protocols are included for stable context. For this turn, obey ONLY the rules in <active_protocol>.
<combat_protocol>
{combat}
</combat_protocol>
<social_protocol>
{social}
</social_protocol>
<active_protocol>{active}</active_protocol>
</protocols_reference>
{style}
{oc}"""


def _compile_system_prompt_compact(tier: str, user_char: str) -> str:
    """Smaller system text: single protocol only (saves tokens on free APIs)."""
    lib = _load_prompt_library()
    kernel = lib["kernel"]["content"].replace("{user_character}", user_char)
    style = lib["style"]["content"]
    protocol = lib["social"]["content"] if tier == "tier3" else lib["combat"]["content"]
    return kernel + "\n" + protocol + "\n" + style + "\n" + _output_contract_narration()


def compile_system_prompt(tier: str, user_char: str, economy: Optional[dict] = None) -> str:
    economy = economy or {}
    if economy.get("compact_narration_system"):
        return _compile_system_prompt_compact(tier, user_char)
    return _compile_system_prompt_dual(tier, user_char)


def _sort_scene_characters(characters):
    """Deterministic roster order across turns (stable prompts, reproducible combat lines)."""
    if not characters:
        return []
    return sorted(characters, key=lambda c: (c.get("name") or "").lower())


def _baseline_world_rules_text(state, max_chars: Optional[int] = None) -> str:
    """Full static world.json string fields in sorted key order (deterministic baseline)."""
    rules = getattr(state, "world_rules", None) or {}
    if not rules:
        return "No world-rule context loaded."
    chunks = []
    for key in sorted(rules.keys()):
        val = rules[key]
        if isinstance(val, str) and val.strip():
            chunks.append(f"## {key}\n{val.strip()}")
    text = "\n\n".join(chunks) if chunks else "No world-rule context loaded."
    if max_chars is not None and len(text) > max_chars:
        return text[: max_chars - 40].rstrip() + "\n\n[… world rules truncated …]"
    return text


def _clamp_plain_text(text: str, max_chars: Optional[int]) -> str:
    if max_chars is None or text is None or max_chars <= 0:
        return text or ""
    if len(text) <= max_chars:
        return text
    return text[: max_chars - 28].rstrip() + "\n[… truncated …]"


def load_system_prompts():
    with open(BASE / "system_prompts.json", "r", encoding="utf-8") as f:
        return json.load(f)

SYSTEM_PROMPTS = load_system_prompts()

def create_context(
    state_manager,
    characters=[],
    response_length="medium",
    user_character="",
    scene="",
    mode="api",
    token_economy_preset: Optional[str] = None,
    rp_style: str = "balanced",
    use_inventory: Optional[bool] = None,
):
    system = SYSTEM_PROMPTS.get(mode, SYSTEM_PROMPTS.get("api"))
    
    config = state_manager.config
    
    system = system.replace("{system_directive}", config.get("system_directive", "You are a roleplay engine."))
    system = system.replace("{narrator_style}", config.get("narrator_style", "Be descriptive and objective."))
    
    forbidden_list = "\n- ".join(config.get("forbidden_words", []))
    system = system.replace("{forbidden_words}", forbidden_list)
    
    system = system.replace("{magic_system}", config.get("terminology", {}).get("magic_system", "magic"))
    system = system.replace("{ultimate_move}", config.get("terminology", {}).get("ultimate_move", "ultimate attack"))

    token_economy = resolve_token_economy(config, token_economy_preset)
    max_hist = token_economy.get("max_history_turns")
    max_his_size = int(max_hist) if max_hist is not None else 5
    
    runtime_cfg = (config.get("system_runtime") or {})
    chrono_cfg = runtime_cfg.get("chrono_tracker") or {}
    start_minutes = int(chrono_cfg.get("start_minutes", 9 * 60))
    day_start = int(chrono_cfg.get("start_day", 1))
    # 0=SUN … 6=SAT — UI aligns "Day N" weekday strip; optional in world config.json system_runtime.chrono_tracker
    start_weekday = int(chrono_cfg.get("start_weekday", 0)) % 7

    if use_inventory is None:
        # Romance / slice style defaults to lower mechanical friction.
        use_inventory = rp_style not in {"romance", "slice", "slice_of_life"}

    global_inv_seed = runtime_cfg.get("global_inventory") or []
    if not isinstance(global_inv_seed, list):
        global_inv_seed = []

    return {
        "state_manager": state_manager,
        "system": system,
        "mode": mode,
        "history": [],
        "max_his_size": max_his_size,
        "important":[],
        "characters": characters,
        "response_length": response_length,
        "world_state": "",
        "scene": scene,
        "user_character": user_character,
        "user_character_label": "",
        "seen_techniques": [],
        "turn_count": 0,
        "event_log": [],
        "token_economy": token_economy,
        "rp_style": rp_style,
        "use_inventory": bool(use_inventory),
        "global_inventory": list(global_inv_seed),
        "chrono": {
            "enabled": bool(chrono_cfg.get("enabled", True)),
            "minutes_per_turn": int(chrono_cfg.get("minutes_per_turn", 5)),
            "day": day_start,
            "minutes": max(0, min(24 * 60 - 1, start_minutes)),
            "start_weekday": start_weekday,
            "last_tick_turn": 0,
        },
        "inference": {},
        "memory_session_id": str(uuid.uuid4()),
        "memory_migrated": False,
        "style_sample": "",
        "memory_router_tier": "B",
        "memory_embeddings_enabled": False,
    }


def prepend_style_reference(system: str, style_sample: str) -> str:
    s = (style_sample or "").strip()
    if not s:
        return system
    excerpt = s[:900].replace('"', "'")
    block = (
        f'<style_reference>\nExample of this character\'s voice:\n"{excerpt}"\n</style_reference>\n\n'
    )
    return block + (system or "")


def add_to_history(context, message):
    context["history"].append(message)
    if len(context["history"]) > context["max_his_size"]:
        context["history"].pop(0)

def add_to_pinned(context, message):
    context["important"].append(message)

def unpin(context, message):
    context["important"].remove(message)


def _format_clock(minutes: int) -> str:
    m = int(minutes) % (24 * 60)
    hh = m // 60
    mm = m % 60
    return f"{hh:02d}:{mm:02d}"


def advance_chrono(context, turns: int = 1) -> dict:
    """
    Deterministic chrono tick. Called once per completed turn.
    """
    ch = context.setdefault("chrono", {})
    if not ch.get("enabled", False):
        return ch
    per_turn = int(ch.get("minutes_per_turn", 5))
    add = max(0, int(turns)) * max(0, per_turn)
    cur = int(ch.get("minutes", 0)) + add
    day = int(ch.get("day", 1))
    while cur >= 24 * 60:
        cur -= 24 * 60
        day += 1
    ch["minutes"] = cur
    ch["day"] = day
    return ch


_TIME_HINT_TOKENS = {
    "time", "clock", "noon", "midnight", "sunrise", "sunset", "morning", "evening",
    "night", "tomorrow", "today", "yesterday", "later", "schedule", "appointment",
    "train", "bus", "deadline", "curfew", "open", "closed",
}


def should_surface_time(user_input: str, npc_decisions: str = "", narration: str = "") -> bool:
    blob = f"{user_input} {npc_decisions} {narration}".lower()
    return any(tok in blob for tok in _TIME_HINT_TOKENS)

SAVES_DIR = BASE / "saves"
SAVES_DIR.mkdir(exist_ok=True)

def _generate_session_id(world, scene, label=None):
    from datetime import datetime
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    if label:
        safe_label = "".join(c if c.isalnum() or c in "_ -" else "" for c in label).strip().replace(" ", "_")[:30]
        return f"{world}_{safe_label}_{ts}"
    safe_scene = "".join(c if c.isalnum() or c in "_ -" else "" for c in scene).strip().replace(" ", "_")[:20]
    return f"{world}_{safe_scene}_{ts}"

def save_session(context, session_id=None, label=None, turn_log=None):
    from datetime import datetime
    
    if not session_id:
        session_id = _generate_session_id(
            context.get("state_manager", {}).world_name if hasattr(context.get("state_manager"), "world_name") else "unknown",
            context.get("scene", "untitled"),
            label
        )
    
    save_data = {k: v for k, v in context.items() if k != "state_manager"}
    
    # Extract world name safely (never persist object reprs into metadata.world)
    sm = context.get("state_manager")
    world_name = "unknown"
    if sm is not None and hasattr(sm, "world_name"):
        wn = getattr(sm, "world_name", None)
        if isinstance(wn, str) and wn.strip():
            world_name = wn.strip()
    world_name = coerce_session_world_slug(world_name, context=context, session_id=str(session_id))

    session = {
        "metadata": {
            "session_id": session_id,
            "world": world_name,
            "scene": context.get("scene", ""),
            "user_character": context.get("user_character", ""),
            "turn_count": context.get("turn_count", 0),
            "label": label or context.get("scene", "Untitled"),
            "created_at": datetime.now().isoformat(),
            "updated_at": datetime.now().isoformat(),
            "mode": context.get("mode", "api")
        },
        "context": save_data,
        "turn_log": turn_log or []
    }

    old = db_load_session(session_id) if session_id else None
    if not old:
        old = load_legacy_json_file(session_id) if session_id else None
    if old and (old.get("metadata") or {}).get("created_at"):
        session["metadata"]["created_at"] = old["metadata"]["created_at"]

    persist_session(session)
    return session_id


def load_session(session_id):
    data = db_load_session(session_id)
    if data is not None:
        return data
    return load_legacy_json_file(session_id)


def list_sessions():
    """Merge SQLite sessions with any legacy JSON not yet imported (import runs on API startup)."""
    by_id = {}
    for meta in list_sessions_meta():
        sid = meta.get("session_id")
        if sid:
            by_id[sid] = meta
    for fp in sorted(SAVES_DIR.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True):
        try:
            with open(fp, "r", encoding="utf-8") as f:
                data = json.load(f)
            sid = (data.get("metadata") or {}).get("session_id")
            if not sid or sid in by_id:
                continue
            meta = data.get("metadata", {})
            meta["turn_log_count"] = len(data.get("turn_log", []))
            meta.setdefault("session_id", sid)
            meta["world"] = coerce_session_world_slug(
                meta.get("world"),
                context=data.get("context") or {},
                session_id=sid,
            )
            by_id[sid] = meta
        except Exception:
            continue
    return sorted(
        by_id.values(),
        key=lambda m: m.get("updated_at") or m.get("created_at") or "",
        reverse=True,
    )


def delete_session(session_id):
    had_json = (SAVES_DIR / f"{session_id}.json").is_file()
    ok = db_delete_session(session_id)
    delete_legacy_json_file(session_id)
    return ok or had_json


_SESSION_LABEL_MAX = 200


def patch_session_metadata(session_id: str, *, label: Optional[str]) -> bool:
    """Update stored session metadata (e.g. display label) without an active GAME_SESSION."""

    sid = str(session_id or "").strip()
    if not sid:
        return False
    data = load_session(sid)
    if not data:
        return False
    meta = dict(data.get("metadata") or {})
    meta.setdefault("session_id", sid)
    t = str(label).strip()
    if t:
        meta["label"] = t[:_SESSION_LABEL_MAX]
    else:
        meta.pop("label", None)
    ctx = data.get("context")
    tl = data.get("turn_log")
    persist_session(
        {
            "metadata": meta,
            "context": ctx if isinstance(ctx, dict) else {},
            "turn_log": tl if isinstance(tl, list) else [],
        },
        bump_updated_at=False,
    )
    return True


def export_session(session_id):
    """Package a saved session for download/export."""
    data = load_session(session_id)
    if not data:
        return None
    data["export_info"] = {
        "exported_at": __import__("datetime").datetime.now().isoformat(),
        "engine": "ElephantTavern",
        "format_version": "1.1",
        "storage": "sqlite",
    }
    return data


def import_session(session_data):
    """Import a previously exported session. Returns the session_id."""
    meta = session_data.get("metadata", {})
    session_id = meta.get("session_id")
    if not session_id:
        from datetime import datetime
        session_id = f"imported_{datetime.now().strftime('%Y%m%d_%H%M%S')}"
        meta["session_id"] = session_id
        session_data["metadata"] = meta
    session_data.pop("export_info", None)
    persist_session(session_data)
    return session_id


def record_narration_feedback(world: str, sentiment: str, user_input: str, narration: str, note: str = "") -> int:
    """Persist /good or /bad preference (not model training — prompt steering only)."""
    return add_narration_feedback(world, sentiment, user_input, narration, note)


def _char_to_narrator_block(character, turn_count: int = 0, context=None, force_pruned: bool = False):
    from engine.authoring import expand_authoring_placeholders

    condition_text = ", ".join(character.get('state', {}).get('conditions', [])) or 'none'
    base_techniques = ", ".join(character.get('base_techniques', [])) or 'none'
    unlocked_techniques = ", ".join(character.get('state', {}).get('unlocked_techniques', [])) or 'none'
    form = character.get('state', {}).get('form', 'base')
    stats = character.get('state', {}).get('stats', {})

    ctx = context or {}
    user = user_character_label_for_prompt(ctx)
    world = ""
    sm = ctx.get("state_manager")
    if sm is not None and hasattr(sm, "world_name"):
        world = sm.world_name or ""

    profile_bits = []
    for label, fld in (
        ("Gender", "gender"),
        ("Height", "height"),
        ("Species", "species"),
        ("Eyes", "eye_color"),
        ("Favorite food", "fav_food"),
    ):
        v = character.get(fld)
        if v is not None and str(v).strip():
            profile_bits.append(f"**{label}:** {v}")

    tmpl_raw = (character.get("dialogue_templates") or "").strip()
    tmpl_block = ""
    if tmpl_raw:
        expanded = expand_authoring_placeholders(
            tmpl_raw,
            user=user,
            character_name=character.get("name", ""),
            world=world,
        )
        tmpl_block = f"\n**Example phrasing (expanded for this session):**\n{expanded}\n"

    extra = ("\n" + "\n".join(profile_bits)) if profile_bits else ""

    use_inventory = bool(ctx.get("use_inventory", True))
    rp_style = str(ctx.get("rp_style") or "balanced").strip().lower()
    inventory_enabled = use_inventory and rp_style not in {"romance", "slice", "slice_of_life"}
    inv_full = (
        format_inventory_for_prompt(character.get("state", {}).get("inventory") or [], max_chars=320)
        if inventory_enabled
        else "suppressed for this RP style"
    )
    inv_pruned = (
        format_inventory_for_prompt(character.get("state", {}).get("inventory") or [], max_chars=200)
        if inventory_enabled
        else "suppressed for this RP style"
    )

    if turn_count == 0 and not force_pruned:
        # Full profile on init turn
        appearance = character.get('appearance', 'none')
        goals = ", ".join(character.get('goals', [])) or 'none'
        psychology = character.get('psychology_and_rp', character.get('personality', 'none'))
        speech = character.get('speech_style', 'none')
        return f"""## {character['name']}{extra}
**Appearance:** {appearance}
**Inventory:** {inv_full}
**Goals:** {goals}
**Psychology:** {psychology}
**Speech Style:** {speech}
**Base Techniques:** {base_techniques}
**Unlocked Techniques:** {unlocked_techniques}{tmpl_block}"""
    else:
        # Pruned profile — keep Appearance + combat summary every turn so the model cannot "forget" gear.
        appearance = character.get("appearance", "none")
        combat_b = (character.get("combat_behavior") or "none").strip()
        if len(combat_b) > 240:
            combat_b = combat_b[:237].rstrip() + "…"
        return f"""## {character['name']}
**Appearance:** {appearance}
**Inventory:** {inv_pruned}
**Combat behavior:** {combat_b}
**Base Techniques:** {base_techniques}
**Unlocked Techniques:** {unlocked_techniques}"""


def _build_combat_status_block(context, characters=None):
    # Legacy function: replaced by _build_deterministic_state_block
    return ""

def _detect_tier(user_input, context):
    lower = user_input.lower()
    state = context["state_manager"]
    
    tier1_keywords = ["domain expansion", "domain expand", "bankai", "ultimate", "maximum", "overdrive", "special attack", "field expansion"] 
    if any(k in lower for k in tier1_keywords):
        return "tier1"

    seen = context.get("seen_techniques",[])
    for tech_name in state.techniques.keys():
        if tech_name.lower() in lower and tech_name not in seen:
            return "tier1"

    tier2_keywords =["attack", "hit", "strike", "slash", "blast", "fire", "throw", "punch", "kick", "deploy", "activate", "counter", "block", "dodge"]
    if any(k in lower for k in tier2_keywords):
        return "tier2"

    return "tier3"

def _update_seen_techniques(user_input, context):
    state = context["state_manager"]
    seen = context.get("seen_techniques",[])
    lower = user_input.lower()
    for tech_name in state.techniques.keys():
        if tech_name.lower() in lower and tech_name not in seen:
            seen.append(tech_name)
    context["seen_techniques"] = seen

def build_decision_prompt(context, user_input):
    ut = context.get("user_character") or ""
    npcs = []
    for c in context["characters"]:
        if character_matches_user_token(c, ut):
            continue
        npcs.append(c)
    
    npcs.sort(key=lambda x: x["name"].lower())


    if not npcs:
        return ""

    relationship_lines = []
    for char in npcs:
        rels = char.get("state", {}).get("relationships", {})
        # Only list relationships with people actually present in the scene
        present_rels = {k: v for k, v in rels.items() if any(c["name"].lower() == k.lower() for c in npcs)}
        
        if present_rels:
            rel_str = ", ".join([f"{k} ({v})" for k, v in present_rels.items()])
            relationship_lines.append(f"- {char['name']} sees: {rel_str}")
    
    social_map = "\n".join(relationship_lines) if relationship_lines else "No established relationships."

    npc_blocks =[]
    for npc in npcs:
        goals = ", ".join(npc.get("goals",[])) or "none"
        enemies = ", ".join(npc.get("enemies",[])) or "none"
        base_techniques = ", ".join(npc.get("base_techniques",[])) or "none"
        unlocked_techniques = ", ".join(npc.get("state", {}).get("unlocked_techniques",[])) or "none"

        npc_blocks.append(f"""## {npc["name"]}
**Goals:** {goals}
**Enemies:** {enemies}
**Psychology:** {npc.get("psychology_and_rp", npc.get("personality", "none"))}
**Combat Behavior:** {npc.get("combat_behavior", "none")}
**Available Techniques:** {base_techniques}, {unlocked_techniques}""")

    npc_text = "\n\n".join(npc_blocks)
    npc_names = [c["name"] for c in npcs]

    combat_status_text = _build_combat_status_block(context)

    json_template = "{{\n  \"environment_event\": \"...\",\n" + ",\n".join([
        f'  "{name}": {{\n    "action": "...",\n    "dialogue": "...",\n    "target": "..."\n  }}'
        for name in npc_names
    ]) + "\n}}"

    spawnables = context["state_manager"].config.get(
        "spawnable_entities",
        ["spirit_swarm", "divine_dog_totality", "nue", "rabbit_escape"],
    )
    spawnables_text = ", ".join(spawnables)

    return f"""<scene>
{context["scene"]}
</scene>

<user_action>
{user_character_label_for_prompt(context)}: "{user_input}"
</user_action>

<npcs>
{npc_text}
</npcs>

{combat_status_text}

[SPAWNABLE ENTITIES]
The following entities exist in the database and can be summoned using [SYS_COMMAND: /spawn "Name"]:
{spawnables_text}

[RELATIONSHIP INSTRUCTIONS]
- REFER TO <social_map>: Do not attack characters listed as allies, family, or friends unless NPC's Goals/Psychology explicitly demand betrayal.
- CHECK COMBAT STATE: If any character has taken damage or used energy, the scene is in COMBAT. NPCs must act tactically.
- TARGETING: If a character has the 'Incapacitated' condition, they are DEFEATED. NPCs must stop attacking them and pivot to the next enemy or check on allies.
- PROGRESSION: Do not repeat 'approaching' or 'closing in' for multiple turns. If an NPC was 'closing in' last turn, they MUST land their strike or perform their technique this turn.
- Output ONLY raw JSON matching this structure:
{json_template}
"""

def character_matches_user_token(character: Optional[dict], user_token: str) -> bool:
    """True if roster entry `character` is the player controlled by `user_token` (id, key, or display name)."""
    if not character or not user_token:
        return False
    ut = user_token.strip().lower()
    if not ut:
        return False
    cid = str(character.get("character_id") or character.get("char_key") or "").strip().lower()
    if cid and cid == ut:
        return True
    cname = str(character.get("name") or "").strip().lower()
    if not cname:
        return False
    if cname == ut:
        return True
    if ut in cname or cname in ut:
        return True
    return False


def _normalize_user_display_name(raw: str) -> str:
    """
    Keep a readable player label for prompts.
    - "joh_persona" -> "Joh Persona"
    - "JOH PERSONA" -> "Joh Persona"
    """
    s = str(raw or "").strip()
    if not s:
        return ""
    if s.lower() == "you":
        return "You"
    had_underscore = "_" in s
    if had_underscore:
        s = s.replace("_", " ")
    letters = [ch for ch in s if ch.isalpha()]
    if letters and all(ch.isupper() for ch in letters):
        s = s.title()
    elif had_underscore and letters and all(ch.islower() for ch in letters):
        s = s.title()
    return s


def get_active_character(context, name):
    if not name:
        return None
    name = name.strip()
    for character in context["characters"]:
        if character_matches_user_token(character, name):
            return character
    return None


def user_character_label_for_prompt(context: dict) -> str:
    """Display name for prompts and UI; keeps canonical id in user_character."""
    label = str(context.get("user_character_label") or "").strip()
    if label:
        return _normalize_user_display_name(label) or label
    uc = get_active_character(context, context.get("user_character") or "")
    n = str((uc or {}).get("name") or "").strip()
    if n:
        return _normalize_user_display_name(n) or n
    raw = str(context.get("user_character") or "").strip()
    return _normalize_user_display_name(raw) or "Player"


def ensure_user_character_label(context: dict, persona_name: str = "") -> None:
    """Populate user_character_label after init or load (persona display name wins)."""
    pn = str(persona_name or "").strip()
    if pn:
        context["user_character_label"] = _normalize_user_display_name(pn) or pn
        return
    if str(context.get("user_character_label") or "").strip():
        context["user_character_label"] = (
            _normalize_user_display_name(context.get("user_character_label")) or context.get("user_character_label")
        )
        return
    uc = get_active_character(context, context.get("user_character") or "")
    label = str((uc or {}).get("name") or "").strip()
    if not label:
        label = str(context.get("user_character") or "").strip()
    context["user_character_label"] = _normalize_user_display_name(label) or "Player"


def _canon_id(name: str) -> str:
    return (name or "").strip().lower().replace(" ", "_")


def _dialogue_bank_active_ids(scene_npcs, roster_chars):
    """
    Exchange JSONL often uses roster keys (e.g. 'maki', 'yuta') while scene cards use display names
    ('Maki Zenin' -> maki_zenin). Include both so participant_mode subset/exact can match.
    """
    ids = set()
    roster_chars = roster_chars or {}
    for c in scene_npcs:
        name = (c or {}).get("name") or ""
        if not name:
            continue
        ids.add(_canon_id(name))
        low = name.strip().lower()
        for key, data in roster_chars.items():
            dname = (data.get("name") or "").strip().lower()
            if dname and dname == low:
                ids.add(_canon_id(key))
                break
    return list(ids)


def _chrono_prompt_block(context, user_input: str, npc_decisions: str) -> str:
    ch = context.get("chrono") or {}
    if not ch.get("enabled", False):
        return ""
    if not should_surface_time(user_input, npc_decisions, ""):
        return ""
    day = int(ch.get("day", 1))
    minutes = int(ch.get("minutes", 0))
    return f"""<chrono>
Day: {day}
Time: {_format_clock(minutes)}
Use this only when timing matters for narrative accuracy (appointments, day/night, opening hours, urgency).
</chrono>
"""


def _global_inventory_prompt_block(context) -> str:
    if not bool(context.get("use_inventory", True)):
        return ""
    rp_style = str(context.get("rp_style") or "balanced").strip().lower()
    if rp_style in {"romance", "slice", "slice_of_life"}:
        return ""
    inv = context.get("global_inventory") or []
    if not inv:
        rendered = "none"
    else:
        parts = []
        for it in inv[:30]:
            if isinstance(it, dict):
                nm = str(it.get("name") or it.get("id") or "?")
                qty = int(it.get("qty", 1) or 1)
                parts.append(f"{nm} ×{qty}" if qty != 1 else nm)
            else:
                parts.append(str(it))
        rendered = ", ".join(parts) if parts else "none"
    return f"""<global_inventory>
{rendered}
</global_inventory>
"""


# Categories suppressed from the deterministic state block because they are
# already rendered elsewhere (character profile block) or are noisy shim data.
_SUPPRESSED_ATTR_PREFIXES = frozenset({"profile", "legacy", "world", "procedural_rule"})


def _build_deterministic_state_block(context) -> str:
    """Fetch ALL current attributes for active characters from the DB.

    Uses bulk queries (2 total instead of 2×N) and injects every attribute
    category — vitals, status, inventory, location, knowledge, etc. —
    grouped by prefix.  Only ``profile.*`` and ``legacy.*`` are suppressed
    (profile data is already in the character narrator block; legacy keys
    are noisy shim artefacts).
    """
    if bool(context.get("memory_isolated")):
        return "Character DM memory mode: deterministic world-state graph is isolated."
    chars = context.get("characters") or []
    session_id = context.get("memory_session_id")
    te = context.get("token_economy") or {}
    max_chars = int(te.get("max_state_chars") or 3000)

    # --- Agenda lookup (unchanged) ---
    agendas_by_name: dict = {}
    if get_active_agendas and session_id:
        agendas = get_active_agendas(session_id)
        for a in agendas:
            agendas_by_name.setdefault(a['entity_name'], []).append(a)

    # --- BULK entity-ID resolution: 1 query instead of N ---
    char_names = [c.get("name") for c in chars if c.get("name")]
    name_to_eid = get_entity_ids_by_names(char_names) if char_names else {}
    eid_list = list(name_to_eid.values())

    # --- BULK attribute fetch: 1 query instead of N ---
    all_attrs = get_active_attributes_bulk(eid_list) if eid_list else {}

    lines: list[str] = []
    for c in chars:
        name = c.get("name")
        eid = name_to_eid.get(name)
        if not eid:
            continue

        attrs = all_attrs.get(eid, {})

        # Group attributes by category prefix
        categories: dict[str, dict[str, object]] = {}
        for key, val in attrs.items():
            prefix = key.split(".", 1)[0] if "." in key else "misc"
            if prefix in _SUPPRESSED_ATTR_PREFIXES:
                continue
            short_key = key.split(".", 1)[1] if "." in key else key
            categories.setdefault(prefix, {})[short_key] = val

        # Render categories in stable order
        parts: list[str] = []
        for cat in sorted(categories.keys()):
            kvs = categories[cat]
            rendered = ", ".join(f"{k}={v}" for k, v in kvs.items())
            parts.append(f"[{cat}] {rendered}")

        attr_str = " | ".join(parts)

        # Append Agendas
        char_agendas = agendas_by_name.get(name, [])
        for a in char_agendas:
            block_txt = f" (Blocked: {a['blocking_condition']})" if a.get('blocking_condition') else ""
            agenda_str = f"Agenda: {a['goal']} (Progress: {a['progress']}){block_txt}"
            attr_str += f" | {agenda_str}"

        # Append Voice
        if get_entity_voice:
            voice = get_entity_voice(eid)
            if voice:
                voice_str = f"Voice [Verbosity={voice.get('verbosity')}, Formality={voice.get('formality')}, Directness={voice.get('directness')}]"
                if voice.get('characteristic'): voice_str += f" Traits: {voice.get('characteristic')}."
                if voice.get('emotional_tell'): voice_str += f" Under stress: {voice.get('emotional_tell')}."
                if voice.get('avoids'): voice_str += f" Avoids: {voice.get('avoids')}."
                attr_str += f"\n  - {voice_str}"

        # Append Memos
        if get_entity_memos:
            memos = get_entity_memos(eid)
            for m in memos:
                attr_str += f"\n  - Memo regarding {m.get('object_name')}: {m.get('memo')}"

        if attr_str:
            lines.append(f"{name}: {attr_str}")

    if not lines:
        return "No dynamic entity state tracked."

    result = "\n".join(lines)
    if len(result) > max_chars:
        result = result[:max_chars - 40].rstrip() + "\n[… state block truncated …]"
    return result

def _build_active_relations_block(context) -> str:
    """Fetch active relationships from the DB."""
    if bool(context.get("memory_isolated")):
        return "Character DM memory mode: active relations are isolated per session."
    session_id = context.get("memory_session_id")
    rels = get_active_relations(session_id)
    if not rels:
        return "No active relations tracked."
    
    lines = []
    for r in rels:
        lines.append(f"{r['subject']} -> {r['object']}: {r['predicate']} (strength={r['strength']}, valence={r['valence']})")
    
    return "\n".join(lines)

def build_prompt(context, user_input, npc_decisions="", tier=None):
    state = context["state_manager"]
    active = context["characters"]
    active_sorted = _sort_scene_characters(active)
    te = context.get("token_economy") or {}
    wrmc = te.get("world_rules_max_chars")
    wrmc_i = int(wrmc) if wrmc is not None else None
    force_pruned = bool(te.get("always_pruned_character_profiles"))
    tech_cap = te.get("technique_text_max_chars")
    tech_cap_i = int(tech_cap) if tech_cap is not None else None

    turn_count = context.get("turn_count", 0)
    for c in active_sorted:
        ensure_state_inventory(c)
    char_text = "\n\n".join(
        [_char_to_narrator_block(c, turn_count, context, force_pruned=force_pruned) for c in active_sorted]
    )

    mechanics_block = ""

    # Prefer hybrid semantic retrieval with deterministic permission gating.
    world_text = ""
    retrieval_query = (user_input + " " + context["scene"] + " " + npc_decisions).strip()
    user_char = get_active_character(context, context.get("user_character", ""))
    allowed_for_user = []
    if user_char:
        allowed_for_user = user_char.get("base_techniques", []) + user_char.get("state", {}).get("unlocked_techniques", [])

    rag_k = te.get("rag_top_k")
    rag_mc = te.get("rag_max_chars")
    retrieved = state.retrieve_knowledge(
        retrieval_query,
        allowed_for_user,
        top_k=int(rag_k) if rag_k is not None else None,
        max_chars=int(rag_mc) if rag_mc is not None else None,
    )
    retrieval_debug = state.get_retrieval_debug()
    if retrieved:
        retrieved_tech = [d for d in retrieved if d.get("source_type") == "technique"]
        retrieved_rules = [d for d in retrieved if d.get("source_type") == "world_rule"]
        retrieved_rules.sort(key=lambda d: (d.get("title") or "").lower())

        if retrieved_tech:
            seen_titles = set()
            tech_lines = []
            for d in retrieved_tech:
                t = d.get("title")
                if not t or t in seen_titles:
                    continue
                seen_titles.add(t)
                body = state.techniques.get(t, "") or ""
                body = _clamp_plain_text(body, tech_cap_i)
                tech_lines.append(f"**{t}**: {body}")
            mechanics_block = "\n".join(tech_lines) if tech_lines else "No additional technique constraints loaded."
        else:
            mechanics_block = "No additional technique constraints loaded."
        if retrieved_rules:
            world_text = "\n".join(
                [
                    f"[{d['title']}] {d['text'].split(chr(10), 1)[1] if chr(10) in d['text'] else d['text']}"
                    for d in retrieved_rules
                ]
            )
        if not (world_text or "").strip():
            world_text = (
                _baseline_world_rules_text(state) if state.world_rules else "No world-rule context loaded."
            )
        context["_last_retrieval_debug"] = {
            **retrieval_debug,
            "path": "hybrid_retrieval",
            "fallback_used": bool(retrieval_debug.get("permission_fallback_inject")),
        }
    else:
        world_text = (
            _baseline_world_rules_text(state) if state.world_rules else "No world-rule context loaded."
        )

        if allowed_for_user:
            safe_list = ", ".join(sorted(set(allowed_for_user)))
            mechanics_block = f"Allowed techniques for {user_character_label_for_prompt(context)}: {safe_list}"
        else:
            mechanics_block = "No additional technique constraints loaded."

        context["_last_retrieval_debug"] = {
            **retrieval_debug,
            "path": "minimal_deterministic_fallback",
            "fallback_used": True,
            "legacy_removed": True,
            "fallback_world_rules": "baseline_sorted_keys",
            "fallback_allowed_techniques_count": len(set(allowed_for_user)),
        }

    standalone_world_text = (context.get("standalone_world_context") or "").strip()
    if standalone_world_text:
        world_text = standalone_world_text

    if wrmc_i is not None and (world_text or "").strip():
        world_text = _clamp_plain_text(world_text, wrmc_i)

    from engine.memory_retrieval import retrieve_memory_context

    _mem_session = (context.get("memory_session_id") or "").strip()
    _mem_tok = te.get("memory_context_max_tokens")
    _mem_tok_i = int(_mem_tok) if _mem_tok is not None else 300
    _mem_k = te.get("memory_top_k")
    _mem_k_i = int(_mem_k) if _mem_k is not None else 5

    _mem_sid_int = int(_mem_session) if _mem_session and _mem_session.isdigit() else None
    _active_names = [c.get("name") for c in active_sorted if c.get("name")] or None

    _mem_hits = retrieve_memory_context(
        query=user_input,
        session_id=_mem_sid_int,
        active_entity_names=_active_names,
        limit_per_source=_mem_k_i,
        total_limit=max(_mem_k_i, 5),
    )

    if _mem_hits:
        _epi_lines = [
            f"- Turn {r.get('turn_number', 0)}: {(r.get('content') or '').strip().replace(chr(10), ' ')[:220]}"
            for r in _mem_hits
        ]
        memory_block = "<memory_context>\n[EPISODIC]\n" + "\n".join(_epi_lines) + "\n</memory_context>\n"
    else:
        memory_block = ""

    mech_proc_extra = ""
    mem_dbg = {"mode": "bm25", "session_id": _mem_session, "bm25_hits": len(_mem_hits)}
    context["_last_memory_retrieval_debug"] = mem_dbg
    if (mech_proc_extra or "").strip():
        mechanics_block = (mechanics_block or "").rstrip() + "\n\n" + mech_proc_extra.strip()

    # --- Ensemble dialogue examples (chemistry bank) ---
    _uc_token = context.get("user_character") or ""
    scene_npcs = []
    for c in active_sorted:
        if character_matches_user_token(c, _uc_token):
            continue
        scene_npcs.append(c)

    active_npc_ids = _dialogue_bank_active_ids(scene_npcs, getattr(state, "characters", None))
    inferred_state = "combat" if tier in {"tier1", "tier2"} else "downtime"
    selected_tier = tier or _detect_tier(user_input, context)
    ex_query = f"{user_input} {context['scene']} {npc_decisions}".strip()
    exchanges = state.select_dialogue_exchanges(
        active_ids=active_npc_ids,
        state=inferred_state,
        tier=selected_tier,
        query_text=ex_query,
        economy=te,
    )
    dialogue_debug = state.get_dialogue_bank_debug()
    context["_last_dialogue_bank_debug"] = dialogue_debug

    ensemble_block = ""
    if exchanges:
        rendered = []
        for ex in exchanges:
            lines = "\n".join([f"{ln.get('speaker')}: \"{ln.get('text')}\"" for ln in ex.get("lines", [])])
            rendered.append(
                f"[Exchange {ex.get('id')} | participants: {', '.join(ex.get('participants', []))} | state: {ex.get('state')} | tier: {ex.get('tier')}]\n{lines}"
            )
        ensemble_block = (
            "<ensemble_examples>\n"
            "STYLE REFERENCE ONLY. Preserve interaction dynamics; do not copy lines verbatim.\n\n"
            + "\n\n".join(rendered)
            + "\n</ensemble_examples>\n"
        )

    npc_names = []
    for c in active_sorted:
        if character_matches_user_token(c, _uc_token):
            continue
        npc_names.append(c["name"])
    
    npc_names.sort(key=str.lower)
    npc_string = ", ".join(npc_names) if npc_names else "None"


    resolved_block = f"""<resolved_npc_actions>\n{npc_decisions}\n</resolved_npc_actions>""" if npc_decisions else ""

    combat_status_text = _build_combat_status_block(context, active_sorted)

    pinned_text = ""
    if context["important"]:
        pinned_text = "\n<pinned_memory>\n" + "\n".join(context["important"]) + "\n</pinned_memory>\n"

    world_name = getattr(state, "world_name", "") or ""
    user_cn = user_character_label_for_prompt(context)

    good_lines = recent_good_feedback_excerpts(world_name, limit=3)
    bad_lines = recent_bad_feedback_notes(world_name, limit=2)
    feedback_block = ""
    if good_lines or bad_lines:
        fb_chunks = []
        if good_lines:
            fb_chunks.append(
                "PLAYER-LIKED SNIPPETS (match energy and voice; do not copy verbatim):\n" + "\n---\n".join(good_lines)
            )
        if bad_lines:
            fb_chunks.append(
                "PLAYER-DISLIKED PATTERNS (avoid):\n" + "\n---\n".join(bad_lines)
            )
        feedback_block = "<player_feedback>\n" + "\n\n".join(fb_chunks) + "\n</player_feedback>\n\n"

    # Cache-friendly order: large stable slices first (rules + cast), volatile session + history last,
    # turn-specific tail at the very end (so growing history does not shift earlier prefixes).
    manifest = f"""<context_manifest>
format={ENGINE_USER_PROMPT_FORMAT}
world={world_name}
user_character={user_cn}
</context_manifest>

"""

    hist = chr(10).join(context["history"][-context["max_his_size"] :]) or "No previous actions."
    chrono_block = _chrono_prompt_block(context, user_input, npc_decisions)
    global_inv_block = _global_inventory_prompt_block(context)
    rp_style = str(context.get("rp_style") or "balanced").strip().lower()
    style_hint = (
        "Prioritize emotional continuity and interpersonal detail; use mechanics only when explicitly relevant."
        if rp_style in {"romance", "slice", "slice_of_life"}
        else "Balance narrative flow with mechanics when relevant."
    )

    deterministic_state = _build_deterministic_state_block(context)
    active_relations = _build_active_relations_block(context)
    
    context["_last_injected_state"] = {
        "deterministic_state": deterministic_state,
        "active_relations": active_relations
    }

    return f"""{manifest}[1] STATIC WORLD STATE (KV-cached)
{world_text}

[2] DYNAMIC ENTITY STATE
{deterministic_state}

[3] ACTIVE RELATIONS
{active_relations}

<active_entities>
{char_text}

{combat_status_text}
</active_entities>

<logic_constraints>
{mechanics_block}
</logic_constraints>
{memory_block}<session_snapshot>
# CURRENT SCENE
{context['scene']}
</session_snapshot>
{chrono_block}{global_inv_block}
{feedback_block}{pinned_text}
<history>
{hist}
</history>

<turn_frame>
turn={turn_count}
rp_style={rp_style}
<user_action>
{user_cn}: "{user_input}"
</user_action>

{resolved_block}{ensemble_block}

[DIRECTIVE: RESOLVE STATE]
ALLOWED TO ACT/SPEAK: {npc_string}
FORBIDDEN TO ACT/SPEAK: {user_cn}

1. NPC lines must respond to the player's actual words in <user_action> and each NPC's psychology/goals — not generic interchangeable banter.
2. Plan NPC beats under 'NPC beat plan' in <analysis>; execute in <narration>. If <resolved_npc_actions> is present, follow it for who says/does what.
3. **Gear lock:** Use only props listed in each NPC's **Inventory** and **Appearance** (and innate techniques). Do not invent carried items; do not copy mistaken props from <history> if they contradict Inventory or Appearance.
4. If damage is 0, DO NOT output a /damage command.
5. Ensure no 'Forbidden Constructs' appear in the prose.
6. Style intent: {style_hint}
7. In <narration> prose, put all spoken lines in double quotes (e.g. Name said, "…") so speech is visually distinct from description and action.
Start immediately with <analysis>.
</turn_frame>
"""