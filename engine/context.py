import json
from pathlib import Path
import yaml


BASE = Path(__file__).parent.parent

def compile_system_prompt(tier: str, user_char: str) -> str:
    """JIT-compile the system prompt from library.yaml for the given tier."""
    lib_path = Path(__file__).parent / "prompts" / "library.yaml"
    with open(lib_path, "r", encoding="utf-8") as f:
        lib = yaml.safe_load(f)

    kernel = lib["kernel"]["content"].replace("{user_character}", user_char)
    style = lib["style"]["content"]
    protocol = lib["social"]["content"] if tier == "tier3" else lib["combat"]["content"]

    output_contract = """<output_contract>
You MUST respond using this exact XML schema and no additional wrapper text:

<analysis>
- Intent:
- Technique/Action validation:
- Physics/State check:
- Dialogue Plan:
- Final Verdict: [VALID / INVALID]
</analysis>

<narration>
Write only scene results and NPC reactions according to active protocol.
</narration>
</output_contract>"""

    return kernel + "\n" + protocol + "\n" + style + "\n" + output_contract

def load_system_prompts():
    with open(BASE / "system_prompts.json", "r", encoding="utf-8") as f:
        return json.load(f)

SYSTEM_PROMPTS = load_system_prompts()

def create_context(state_manager, characters=[], response_length="medium", user_character="", scene="", mode="api"):
    system = SYSTEM_PROMPTS.get(mode, SYSTEM_PROMPTS.get("api"))
    
    config = state_manager.config
    
    system = system.replace("{system_directive}", config.get("system_directive", "You are a roleplay engine."))
    system = system.replace("{narrator_style}", config.get("narrator_style", "Be descriptive and objective."))
    
    forbidden_list = "\n- ".join(config.get("forbidden_words", []))
    system = system.replace("{forbidden_words}", forbidden_list)
    
    system = system.replace("{magic_system}", config.get("terminology", {}).get("magic_system", "magic"))
    system = system.replace("{ultimate_move}", config.get("terminology", {}).get("ultimate_move", "ultimate attack"))
    
    return {
        "state_manager": state_manager,
        "system": system,
        "mode": mode,
        "history": [],
        "max_his_size": 5,
        "important":[],
        "characters": characters,
        "response_length": response_length,
        "world_state": "",
        "scene": scene,
        "user_character": user_character,
        "seen_techniques": [],
        "turn_count": 0,
        "event_log": [],
    }

def add_to_history(context, message):
    context["history"].append(message)
    if len(context["history"]) > context["max_his_size"]:
        context["history"].pop(0)

def add_to_pinned(context, message):
    context["important"].append(message)

def unpin(context, message):
    context["important"].remove(message)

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
    
    # Extract world name safely
    world_name = "unknown"
    if hasattr(context.get("state_manager"), "world_name"):
        world_name = context["state_manager"].world_name
    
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
    
    filepath = SAVES_DIR / f"{session_id}.json"
    
    # Preserve created_at if updating existing session
    if filepath.exists():
        try:
            with open(filepath, "r", encoding="utf-8") as f:
                old = json.load(f)
                session["metadata"]["created_at"] = old.get("metadata", {}).get("created_at", session["metadata"]["created_at"])
        except Exception:
            pass
    
    with open(filepath, "w", encoding="utf-8") as f:
        json.dump(session, f, indent=2, default=str)
    
    return session_id

def load_session(session_id):
    filepath = SAVES_DIR / f"{session_id}.json"
    if not filepath.exists():
        return None
    with open(filepath, "r", encoding="utf-8") as f:
        return json.load(f)

def list_sessions():
    sessions = []
    for f in sorted(SAVES_DIR.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True):
        try:
            with open(f, "r", encoding="utf-8") as fp:
                data = json.load(fp)
                meta = data.get("metadata", {})
                meta["turn_log_count"] = len(data.get("turn_log", []))
                sessions.append(meta)
        except Exception:
            continue
    return sessions

def delete_session(session_id):
    filepath = SAVES_DIR / f"{session_id}.json"
    if filepath.exists():
        filepath.unlink()
        return True
    return False


def export_session(session_id):
    """Package a saved session for download/export."""
    filepath = SAVES_DIR / f"{session_id}.json"
    if not filepath.exists():
        return None
    with open(filepath, "r", encoding="utf-8") as f:
        data = json.load(f)
    
    # Add export metadata
    data["export_info"] = {
        "exported_at": __import__("datetime").datetime.now().isoformat(),
        "engine": "ElephantTavern",
        "format_version": "1.0",
        "save_path": str(filepath),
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
    
    # Strip export_info before saving
    session_data.pop("export_info", None)
    
    filepath = SAVES_DIR / f"{session_id}.json"
    with open(filepath, "w", encoding="utf-8") as f:
        json.dump(session_data, f, indent=2, default=str)
    return session_id


def _char_to_narrator_block(character, turn_count: int = 0):
    condition_text = ", ".join(character.get('state', {}).get('conditions', [])) or 'none'
    base_techniques = ", ".join(character.get('base_techniques', [])) or 'none'
    unlocked_techniques = ", ".join(character.get('state', {}).get('unlocked_techniques', [])) or 'none'
    form = character.get('state', {}).get('form', 'base')
    stats = character.get('state', {}).get('stats', {})

    if turn_count == 0:
        # Full profile on init turn
        appearance = character.get('appearance', 'none')
        goals = ", ".join(character.get('goals', [])) or 'none'
        psychology = character.get('psychology_and_rp', character.get('personality', 'none'))
        speech = character.get('speech_style', 'none')
        return f"""## {character['name']}
**Appearance:** {appearance}
**Goals:** {goals}
**Psychology:** {psychology}
**Speech Style:** {speech}
**Base Techniques:** {base_techniques}
**Unlocked Techniques:** {unlocked_techniques}
**Conditions:** {condition_text}
**Form:** {form}
**Stats:** {stats}"""
    else:
        # Pruned profile for subsequent turns
        return f"""## {character['name']}
**Base Techniques:** {base_techniques}
**Unlocked Techniques:** {unlocked_techniques}
**Conditions:** {condition_text}
**Form:** {form}
**Stats:** {stats}"""


def _build_combat_status_block(context):
    math_cfg = context["state_manager"].config.get("system_math", {})
    h_name = math_cfg.get("health_stat", "HP")
    e_name = math_cfg.get("energy_stat", "MP")
    
    res_blocks = []
    for c in context["characters"]:
        stats = c.get("state", {}).get("stats", {"hp": 100, "energy": 100})
        cds = c.get("state", {}).get("cooldowns", {})
        
        statuses = c.get("state", {}).get("status_effects", {})
        status_str = ", ".join([f"{k}[{v}T]" for k, v in statuses.items()]) or "Healthy"
        
        cd_str = ", ".join([f"{k}({v}T)" for k, v in cds.items()]) or "None"
        
        res_blocks.append(
            f"{c['name']} | {h_name}: {stats['hp']} | {e_name}: {stats['energy']} | "
            f"Status: {status_str} | CDs: {cd_str}"
        )
    
    return "<combat_status>\n" + "\n".join(res_blocks) + "\n</combat_status>"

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
    user = context["user_character"].lower()
    npcs =[c for c in context["characters"] if c["name"].lower() != user]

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
{context["user_character"]}: "{user_input}"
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

def get_active_character(context, name):
    if not name:
        return None
    name = name.strip()
    for character in context["characters"]:
        # Check for exact match first
        if character["name"].lower() == name.lower():
            return character
        # Check if search name is part of character name
        if name.lower() in character["name"].lower():
            return character
        # Check if character name is part of search name
        if character["name"].lower() in name.lower():
            return character
    return None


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


def build_prompt(context, user_input, npc_decisions="", tier=None):
    state = context["state_manager"]
    active = context["characters"]

    turn_count = context.get("turn_count", 0)
    char_text = "\n\n".join([_char_to_narrator_block(c, turn_count) for c in active])

    mechanics_block = ""

    # Prefer hybrid semantic retrieval with deterministic permission gating.
    # Fallback to legacy heuristic selection if retriever returns nothing.
    world_text = ""
    retrieval_query = (user_input + " " + context["scene"] + " " + npc_decisions).strip()
    user_char = get_active_character(context, context.get("user_character", ""))
    allowed_for_user = []
    if user_char:
        allowed_for_user = user_char.get("base_techniques", []) + user_char.get("state", {}).get("unlocked_techniques", [])

    retrieved = state.retrieve_knowledge(retrieval_query, allowed_for_user)
    retrieval_debug = state.get_retrieval_debug()
    if retrieved:
        retrieved_tech = [d for d in retrieved if d.get("source_type") == "technique"]
        retrieved_rules = [d for d in retrieved if d.get("source_type") == "world_rule"]

        if retrieved_tech:
            mechanics_block = "\n".join([f"**{d['title']}**: {state.techniques.get(d['title'], '')}" for d in retrieved_tech])
        else:
            mechanics_block = "No additional technique constraints loaded."
        if retrieved_rules:
            world_text = "\n".join([f"[{d['title']}] {d['text'].split(chr(10), 1)[1] if chr(10) in d['text'] else d['text']}" for d in retrieved_rules])
        if not (world_text or "").strip() and state.world_rules and "physics" in state.world_rules:
            world_text = state.world_rules["physics"]
        context["_last_retrieval_debug"] = {
            **retrieval_debug,
            "path": "hybrid_retrieval",
            "fallback_used": bool(retrieval_debug.get("permission_fallback_inject")),
        }
    else:
        # --- Minimal deterministic fallback ---
        # No legacy keyword retrieval here: keep fallback small and stable.
        if state.world_rules and "physics" in state.world_rules:
            world_text = state.world_rules["physics"]
        else:
            world_text = "No world-rule context loaded."

        if allowed_for_user:
            safe_list = ", ".join(sorted(set(allowed_for_user)))
            mechanics_block = f"Allowed techniques for {context.get('user_character', 'user')}: {safe_list}"
        else:
            mechanics_block = "No additional technique constraints loaded."

        context["_last_retrieval_debug"] = {
            **retrieval_debug,
            "path": "minimal_deterministic_fallback",
            "fallback_used": True,
            "legacy_removed": True,
            "fallback_world_rules": "physics_only" if state.world_rules and "physics" in state.world_rules else "none",
            "fallback_allowed_techniques_count": len(set(allowed_for_user)),
        }

    # --- Ensemble dialogue examples (chemistry bank) ---
    scene_npcs = [c for c in active if c["name"].lower() != context["user_character"].lower()]
    active_npc_ids = _dialogue_bank_active_ids(scene_npcs, getattr(state, "characters", None))
    inferred_state = "combat" if tier in {"tier1", "tier2"} else "downtime"
    selected_tier = tier or _detect_tier(user_input, context)
    ex_query = f"{user_input} {context['scene']} {npc_decisions}".strip()
    exchanges = state.select_dialogue_exchanges(
        active_ids=active_npc_ids,
        state=inferred_state,
        tier=selected_tier,
        query_text=ex_query,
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

    npc_names = [c["name"] for c in active if c["name"].lower() != context["user_character"].lower()]
    npc_string = ", ".join(npc_names) if npc_names else "None"

    resolved_block = f"""<resolved_npc_actions>\n{npc_decisions}\n</resolved_npc_actions>""" if npc_decisions else ""
    
    # GET COMBAT STATUS
    combat_status_text = _build_combat_status_block(context)
    
    pinned_text = ""
    if context["important"]:
        pinned_text = "\n<pinned_memory>\n" + "\n".join(context["important"]) + "\n</pinned_memory>\n"

    return f"""<logic_constraints>
{mechanics_block}
</logic_constraints>

<current_state>
# WORLD RULES
{world_text}

# WORLD STATE
{context['world_state'] or 'Nominal'}

# CURRENT SCENE
{context['scene']}
</current_state>

<active_entities>
{char_text}

{combat_status_text}
</active_entities>
{pinned_text}
<history>
{chr(10).join(context['history'][-context['max_his_size']:]) or 'No previous actions.'}
</history>

<user_action>
{context['user_character']}: "{user_input}"
</user_action>

{resolved_block}
{ensemble_block}

[DIRECTIVE: RESOLVE STATE]
ALLOWED TO ACT/SPEAK: {npc_string}
FORBIDDEN TO ACT/SPEAK: {context['user_character']}

1. Plan the exact dialogue for {npc_string} in the <analysis> block under 'Dialogue Plan'.
2. Execute that dialogue in the <narration> block.
3. If damage is 0, DO NOT output a /damage command.
4. Ensure no 'Forbidden Constructs' appear in the prose.
Start immediately with <analysis>.
"""