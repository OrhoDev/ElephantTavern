import json
import re
import time
import uuid
from pathlib import Path
from typing import Optional
import yaml

# Lazy import to avoid circular dep at module load time.
def _load_budget():
    try:
        from engine.model_config import load_budget_config
        return load_budget_config()
    except Exception:
        return None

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
    search_session_turns,
)
from engine.memory_store import (
    get_entity_id_by_name, get_entity_ids_by_names, get_active_attributes,
    get_active_attributes_bulk, get_world_time, get_active_relations, get_entity_voice,
    resolve_entity_attributes_for_context,
    get_location_parent_map,
)
from engine.location_context import (
    build_session_snapshot_text,
    collect_scene_character_locations,
)

from engine.relationship_context import (
    format_edge_with_backstory,
    resolve_relationship_backstory,
)
from engine.inventory import (
    ensure_state_inventory,
    format_carried_items_detail,
    format_inventory_for_prompt,
)

from engine.agenda_manager import get_active_agendas
from engine.analyst_attributes import filter_attributes_for_prompt
from engine.message_format import MESSAGE_FORMAT_PROMPT_BLOCK, format_episodic_turn_content, format_user_action_for_prompt
from engine.context.chrono import (
    advance_chrono,
    chrono_prompt_block as _chrono_prompt_block,
    format_clock as _format_clock,
    should_surface_time,
)
from engine.context.session_blocks import (
    global_inventory_prompt_block as _global_inventory_prompt_block,
    narration_length_hint as _narration_length_hint,
    session_atmosphere_block as _session_atmosphere_block,
)


from engine.paths import data_root, resource_root

BASE = data_root()

# Bumped when user-message layout changes (diagnostics / cache behavior).
ENGINE_USER_PROMPT_FORMAT = "2026.08"

# Presets tighten caps for free-tier API rate limits (Groq TPM/RPM), not dollar
# cost. Default play uses global TokenBudgetConfig + engine NCE defaults (`off`).
TOKEN_ECONOMY_PRESETS = {
    "off": {},
    "moderate": {
        "compact_narration_system": True,
        "max_history_turns": 5,
        "memory_top_k": 5,
        "rag_top_k": 3,
        "rag_max_chars": 1200,
        "dialogue_bank_top_k": 1,
        "dialogue_bank_max_chars": 600,
        "world_rules_max_chars": 8000,
        "technique_text_max_chars": 400,
        "item_text_max_chars": 400,
        "max_state_chars": 2000,
        "narration_max_tokens": 768,
        "decision_max_tokens": 512,
        "memory_broaden_once": True,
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
        "item_text_max_chars": 280,
        "narration_max_tokens": 640,
        "decision_max_tokens": 384,
        "memory_broaden_once": True,
    },
}


def apply_token_budget(context: dict) -> None:
    """Apply DB token-budget caps to context before prompt assembly."""
    budget = _load_budget()
    if budget is None:
        return

    te = context.get("token_economy") or {}

    current_max = context.get("max_his_size", 5)
    if budget.history_turns < current_max:
        context["max_his_size"] = budget.history_turns
        hist = context.get("history")
        if isinstance(hist, list) and len(hist) > budget.history_turns * 2:
            context["history"] = hist[-(budget.history_turns * 2):]

    chars = context.get("characters")
    if isinstance(chars, list) and len(chars) > budget.max_active_entities:
        uc = context.get("user_character") or ""
        user_entries = [c for c in chars if (c.get("name") or "").lower() == uc.lower()]
        other_entries = [c for c in chars if (c.get("name") or "").lower() != uc.lower()]
        context["characters"] = (user_entries + other_entries)[:budget.max_active_entities]

    if budget.rag_max_tokens and not te.get("rag_max_chars"):
        te["rag_max_chars"] = budget.rag_max_tokens * 4
        context["token_economy"] = te

    if not budget.inject_inactive_memos:
        context["_budget_suppress_inactive_memos"] = True


def resolve_token_economy(config: dict, init_preset: Optional[str] = None) -> dict:
    """
    Merge preset + config overrides. init_preset (from UI /api/init) wins over config preset.

    Worlds may store `system_runtime.token_economy` as a preset string (`"moderate"`)
    or as an object (`{ "preset": "moderate", "rag_max_chars": 800 }`).
    """
    raw_field = (config.get("system_runtime") or {}).get("token_economy")
    if isinstance(raw_field, str):
        raw: dict = {}
        config_preset = str(raw_field).strip().lower() or "off"
    elif isinstance(raw_field, dict):
        raw = raw_field
        config_preset = str(raw.get("preset") or "off").strip().lower()
    else:
        raw = {}
        config_preset = "off"

    if init_preset is not None and str(init_preset).strip():
        preset_name = str(init_preset).strip().lower()
    else:
        preset_name = config_preset
    merged: dict = {"preset": preset_name}
    bundle = TOKEN_ECONOMY_PRESETS.get(preset_name) or TOKEN_ECONOMY_PRESETS["off"]
    merged.update(bundle)
    for k, v in raw.items():
        if k == "preset":
            continue
        if v is not None:
            merged[k] = v
    merged.setdefault("referenced_entities_max_hits", 5)
    merged.setdefault("referenced_entities_max_chars", 900)
    return merged


_PROMPT_LIBRARY_CACHE: tuple[Optional[dict], float] = (None, 0.0)


def _load_prompt_library():
    global _PROMPT_LIBRARY_CACHE
    lib_path = Path(__file__).parent.parent / "prompts" / "library.yaml"
    mtime = lib_path.stat().st_mtime
    cached, cached_mtime = _PROMPT_LIBRARY_CACHE
    if cached is not None and cached_mtime == mtime:
        return cached
    with open(lib_path, "r", encoding="utf-8") as f:
        data = yaml.safe_load(f)
    _PROMPT_LIBRARY_CACHE = (data, mtime)
    return data


def _last_narrator_narration_string(history: list) -> str:
    """Extract narration field from the most recent narrator turn when stored as JSON."""
    import json

    for entry in reversed(history or []):
        if isinstance(entry, dict) and str(entry.get("role") or "").lower() == "narrator":
            content = str(entry.get("content") or "").strip()
            if not content:
                continue
            if content.startswith("{"):
                try:
                    doc = json.loads(content)
                    if isinstance(doc, dict) and isinstance(doc.get("narration"), str):
                        return doc["narration"].strip()
                except json.JSONDecodeError:
                    pass
            return content
        if isinstance(entry, str) and entry.strip():
            return entry.strip()
    return ""


def _output_contract_narration() -> str:
    return """<output_contract>
Respond with a single JSON object only: {"narration": "...", "dialogue": [...]}.
narration is one flowing prose string covering description, action, and thought — not
spoken lines. Embed [[Dn:SpeakerName]] markers where each dialogue line interrupts.
dialogue is an array of {"id": "Dn", "speaker": <roster name>, "text": <spoken words>}.
Use standard JSON — double-quoted keys and string values. No quotation marks inside
dialogue text, no beats array, no action/thought types, no XML tags.
Props match <active_entities> Inventory and Appearance — <history> does not override them.
</output_contract>"""


def _use_dramatic_protocol(context: Optional[dict]) -> bool:
    """Prose-first kinetic beats when both techniques and inventory are disabled."""
    if not context:
        return False
    systems = context.get("systems") or {}
    if systems.get("techniques") is False and systems.get("inventory") is False:
        return True
    return False


def _protocol_key_for_turn(tier: str, context: Optional[dict]) -> str:
    ctx = context or {}
    dpr_mode = str(ctx.get("_dpr_mode") or "").strip().lower()
    if dpr_mode == "social" or (not dpr_mode and tier == "tier3"):
        return "social"
    if _use_dramatic_protocol(ctx):
        return "dramatic"
    return "combat"


def _compile_system_prompt(tier: str, user_char: str, protocol_key: str) -> str:
    """System text with a single active protocol block (no protocol bleed)."""
    lib = _load_prompt_library()
    kernel = lib["kernel"]["content"].replace("{user_character}", user_char)
    style = lib["style"]["content"]
    proto_map = {
        "social": lib["social"]["content"],
        "combat": lib["combat"]["content"],
        "dramatic": lib["dramatic"]["content"],
    }
    protocol = proto_map.get(protocol_key, lib["combat"]["content"])
    parts = [kernel, protocol, style]
    pov_block = (lib.get("pov_alignment") or {}).get("content", "").strip()
    if pov_block:
        parts.insert(1, pov_block)
    # Style demo must match the active protocol - a kinetic example on a social
    # turn both wastes budget and pulls the narrator toward action prose.
    example_key = "example_social" if protocol_key == "social" else "example"
    example_block = (lib.get(example_key) or {}).get("content", "").strip()
    if example_block:
        parts.append(example_block)
    parts.append(_output_contract_narration())
    return "\n".join(parts)


def sanitize_kinetic_narration(text: str) -> str:
    """Replace legacy SOUND/IMPACT placeholders if the model still emits them."""
    if not text:
        return text
    text = re.sub(
        r"(?:releasing\s+(?:a\s+)?)?\*{1,3}\s*SOUND\s*/\s*IMPACT\s*\*{0,3}",
        "with a violent crack",
        text,
        flags=re.IGNORECASE,
    )
    text = re.sub(
        r"\*{1,3}\s*SOUND\s*/\s*IMPACT\s*\*{0,3}",
        "a violent crack",
        text,
        flags=re.IGNORECASE,
    )
    return text


# ---------------------------------------------------------------------------
# Session-stable system prompt cache.
# Key: (tier, user_char_lower, compact_flag). All inputs are deterministic
# within a session; the cache avoids re-rendering the large YAML-compiled
# prompt strings on every turn.
# ---------------------------------------------------------------------------
_SYSTEM_PROMPT_CACHE: dict[tuple, str] = {}


def compile_system_prompt(
    tier: str,
    user_char: str,
    context: Optional[dict] = None,
    economy: Optional[dict] = None,
) -> str:
    economy = economy or {}
    protocol_key = _protocol_key_for_turn(tier, context)
    cache_key = (
        tier,
        (user_char or "").strip().lower(),
        protocol_key,
        bool(economy.get("compact_narration_system")),
        3,  # bump when narration output contract changes
    )
    cached = _SYSTEM_PROMPT_CACHE.get(cache_key)
    if cached is not None:
        return cached
    result = _compile_system_prompt(tier, user_char, protocol_key)
    _SYSTEM_PROMPT_CACHE[cache_key] = result
    return result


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
    # Bundled with the app (resource_root), not the writable data dir.
    path = resource_root() / "system_prompts.json"
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)

SYSTEM_PROMPTS = load_system_prompts()

def _starting_scenario_prompt_block(context: dict, turn_count: int = 0) -> str:
    """Opening guidance (tone/stakes/approach) — not the physical location. Turn 0 only."""
    if int(turn_count or 0) > 0:
        return ""
    text = str(context.get("starting_scenario") or "").strip()
    if not text:
        return ""
    return (
        "<starting_scenario>\n"
        "Opening guidance for tone, stakes, and how to approach the start — not a script.\n"
        "Honor CURRENT LOCATION in <session_snapshot>; do not relocate the scene unless the player moves.\n"
        f"{text}\n"
        "</starting_scenario>\n\n"
    )


def create_context(
    state_manager,
    characters=[],
    response_length="medium",
    user_character="",
    scene="",
    starting_scenario: str = "",
    mode="api",
    token_economy_preset: Optional[str] = None,
    rp_style: str = "balanced",
    use_inventory: Optional[bool] = None,
    memory_isolated: bool = False,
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
    _hist_turns = int(max_hist) if max_hist is not None else 5
    max_his_size = max(2, _hist_turns * 2)
    
    runtime_cfg = (config.get("system_runtime") or {})
    chrono_cfg = runtime_cfg.get("chrono_tracker") or {}
    start_minutes = int(chrono_cfg.get("start_minutes", 9 * 60))
    day_start = int(chrono_cfg.get("start_day", 1))
    start_weekday = int(chrono_cfg.get("start_weekday", 0)) % 7

    if use_inventory is None:
        use_inventory = rp_style not in {"romance", "slice", "slice_of_life"}

    global_inv_seed = runtime_cfg.get("global_inventory") or []
    if not isinstance(global_inv_seed, list):
        global_inv_seed = []

    ctx = {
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
        "starting_scenario": str(starting_scenario or "").strip(),
        "user_character": user_character,
        "user_character_label": "",
        "seen_techniques": [],
        "turn_count": 0,
        "event_log": [],
        "token_economy": token_economy,
        "rp_style": rp_style,
        "use_inventory": bool(use_inventory),
        "global_inventory": list(global_inv_seed),
        "memory_isolated": bool(memory_isolated),
        "chrono": {
            "enabled": bool(chrono_cfg.get("enabled", True)),
            "minutes_per_turn": int(chrono_cfg.get("minutes_per_turn", 5)),
            "day": day_start,
            "minutes": max(0, min(24 * 60 - 1, start_minutes)),
            "start_weekday": start_weekday,
            "last_tick_turn": 0,
        },
        "session_prefs": {
            "chapter_turns": 20,
            "chapter_names": {},
            "weather": "",
            "temp": "",
            "narration_verbosity": "normal",
        },
        "inference": {},
        "memory_session_id": str(uuid.uuid4()),
        "memory_migrated": False,
        "style_sample": "",
        "memory_embeddings_enabled": False,
        "nce_active": [],
        "nce_muted_entries": {},
        "combat_active": False,
    }
    from engine.memory_store import ensure_memory_event_id

    ensure_memory_event_id(ctx)
    return ctx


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
    """Append a history row (role-tagged dict or legacy plain string)."""
    from engine.turn_history import ingest_narrator_turn, ingest_player_turn, normalize_history_entry

    hist = context.setdefault("history", [])
    if isinstance(message, dict) and message.get("role"):
        hist.append(normalize_history_entry(message, index=len(hist)))
    else:
        text = str(message or "").strip()
        if not text:
            return
        if len(hist) % 2 == 0:
            hist.append(ingest_player_turn(text))
        else:
            hist.append(ingest_narrator_turn(text))
    if len(hist) > context["max_his_size"]:
        hist.pop(0)


def set_pending_turn(
    context,
    user_input: str,
    narration: str,
    *,
    turn_number: int = 0,
    witnesses: Optional[list] = None,
) -> None:
    """Hold the latest turn until the player submits the next input (regen-safe)."""
    user = str(user_input or "").strip()
    narr = str(narration or "").strip()
    if not user and not narr:
        context.pop("_pending_turn", None)
        return
    context["_pending_turn"] = {
        "user_input": user,
        "narration": narr,
        "turn_number": int(turn_number or context.get("turn_count") or 0),
        "witnesses": list(witnesses or []),
    }


def _episodic_turn_content_complete(user_input: str, narration: str) -> bool:
    narr = str(narration or "").strip()
    if not narr:
        return False
    if narr == "(No narration block returned.)":
        return False
    user = str(user_input or "").strip()
    return bool(user or narr)


def commit_episodic_for_pending_turn(context) -> bool:
    """
    Persist episodic memory when a provisional turn is committed to <history>.
    Skips isolated sessions, empty narration, and duplicate graph-only rows.
    """
    if bool(context.get("memory_isolated")):
        return False
    systems = context.get("systems") or {}
    if systems.get("memory") is False:
        return False

    pending = context.get("_pending_turn")
    if not isinstance(pending, dict):
        return False

    user = str(pending.get("user_input") or "").strip()
    narr = str(pending.get("narration") or "").strip()
    if not _episodic_turn_content_complete(user, narr):
        return False

    from engine.memory_store import replace_turn_episodic_event, resolve_memory_event_id

    mem_sid_int = resolve_memory_event_id(context)
    if not mem_sid_int:
        return False

    turn_no = int(pending.get("turn_number") or context.get("turn_count") or 0)
    if turn_no <= 0:
        return False

    witnesses = pending.get("witnesses")
    if not isinstance(witnesses, list):
        from engine.witness_utils import witnesses_from_context

        witnesses = witnesses_from_context(context)

    content = format_episodic_turn_content(
        user_character_label_for_prompt(context),
        user,
        narr,
    )
    try:
        event_id = replace_turn_episodic_event(
            mem_sid_int,
            turn_no,
            content,
            witnesses=witnesses,
        )
        if event_id:
            import threading

            from engine.memory_retrieval import _embed_and_store_event

            sm_cfg = getattr(context.get("state_manager"), "config", None)
            threading.Thread(
                target=_embed_and_store_event,
                args=(event_id, content, sm_cfg),
                daemon=True,
            ).start()
        return bool(event_id)
    except Exception:
        return False


def commit_pending_turn_to_history(context) -> bool:
    """Commit a provisional turn when the player advances to the next input."""
    from engine.continuation import is_continuation_turn

    pending = context.get("_pending_turn")
    if not isinstance(pending, dict):
        return False
    user = str(pending.get("user_input") or "").strip()
    narr = str(pending.get("narration") or "").strip()
    commit_episodic_for_pending_turn(context)
    from engine.turn_history import ingest_narrator_turn, ingest_player_turn

    if user and not is_continuation_turn(user):
        add_to_history(context, ingest_player_turn(user))
    if narr:
        add_to_history(context, ingest_narrator_turn(narr))
    context.pop("_pending_turn", None)
    return bool((user and not is_continuation_turn(user)) or narr)

def add_to_pinned(context, message):
    context["important"].append(message)

def unpin(context, message):
    context["important"].remove(message)


SAVES_DIR = BASE / "saves"
SAVES_DIR.mkdir(parents=True, exist_ok=True)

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

    sm = context.get("state_manager")
    world_name = "unknown"
    if sm is not None and hasattr(sm, "world_name"):
        wn = getattr(sm, "world_name", None)
        if isinstance(wn, str) and wn.strip():
            world_name = wn.strip()
    world_name = coerce_session_world_slug(world_name, context=context, session_id=str(session_id))

    meta = {
        "session_id": session_id,
        "world": world_name,
        "scene": context.get("scene", ""),
        "user_character": context.get("user_character", ""),
        "user_character_label": str(context.get("user_character_label") or "").strip(),
        "turn_count": context.get("turn_count", 0),
        "label": label or context.get("scene", "Untitled"),
        "created_at": datetime.now().isoformat(),
        "updated_at": datetime.now().isoformat(),
        "mode": context.get("mode", "api"),
    }
    for key in (
        "chat_mode",
        "target_character_id",
        "target_character_name",
        "target_world_id",
        "sandbox_world_id",
        "source_world_id",
        "memory_mode",
        "parent_session_id",
        "fork_turn_number",
        "branch_point_turn",
        "is_branch",
    ):
        val = context.get(key)
        if val is not None and val != "":
            meta[key] = val
    mem_eid = context.get("memory_event_id")
    if mem_eid is not None:
        meta["memory_event_id"] = mem_eid

    session = {
        "metadata": meta,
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
    """Persist /good or /bad preference (not model training - prompt steering only)."""
    return add_narration_feedback(world, sentiment, user_input, narration, note)


def _humanize_schema_field_name(name: str) -> str:
    return str(name or "").replace("_", " ").strip().title() or str(name)


def _format_world_field_value(val) -> str:
    if val is None or val == "":
        return ""
    if isinstance(val, list):
        return ", ".join(str(x).strip() for x in val if str(x).strip())
    return str(val).strip()


def _world_fields_prompt_lines(character: dict, context: dict) -> list:
    """Inject character_schema values - setting identity (lore layer), not combat mechanics."""
    sm = context.get("state_manager")
    if sm is None:
        return []
    cfg = getattr(sm, "config", None) or {}
    wf = character.get("world_fields")
    if not isinstance(wf, dict) or not wf:
        return []
    schema = cfg.get("character_schema") or []
    ordered_keys: list[str] = []
    seen: set[str] = set()
    for row in schema:
        if isinstance(row, dict):
            nm = str(row.get("name") or "").strip()
            if nm and nm not in seen:
                ordered_keys.append(nm)
                seen.add(nm)
    for k in wf:
        ks = str(k).strip()
        if ks and ks not in seen:
            ordered_keys.append(ks)
            seen.add(ks)
    lines: list[str] = []
    for key in ordered_keys:
        val = _format_world_field_value(wf.get(key))
        if not val:
            continue
        lines.append(f"**{_humanize_schema_field_name(key)}:** {val}")
    return lines


def _char_to_narrator_block(
    character,
    turn_count: int = 0,
    context=None,
    force_pruned: bool = False,
    entity_attrs: dict | None = None,
):
    from engine.combat_state import format_vitals_line
    from engine.catalog_patches import format_technique_id_list

    attrs = entity_attrs if isinstance(entity_attrs, dict) else {}
    base_techniques = format_technique_id_list(character.get("base_techniques") or [], attrs)
    unlocked_techniques = format_technique_id_list(
        character.get("state", {}).get("unlocked_techniques") or [],
        attrs,
    )

    ctx = context or {}
    vitals_line = format_vitals_line(character, ctx)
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

    from engine.authoring import character_example_dialogue_for_prompt, expand_dialogue_placeholders

    char_name = str(character.get("name") or "")

    def _expand_profile_text(text: str) -> str:
        raw = str(text or "").strip()
        if not raw:
            return ""
        return expand_dialogue_placeholders(raw, user=user, character_name=char_name, world=world)

    # --- Example injection (full vs voice anchor) ---
    char_name_lower = str(character.get("name") or "").lower()
    _recently_spoke = False
    if turn_count > 0 and char_name_lower:
        recent_hist = (ctx.get("history") or [])[-8:]
        for offset, h_line in enumerate(recent_hist):
            idx = max(0, len(ctx.get("history") or []) - len(recent_hist)) + offset
            from engine.turn_history import history_entry_content

            if char_name_lower in history_entry_content(h_line, index=idx).lower():
                _recently_spoke = True
                break

    use_full_example = (turn_count == 0 and not force_pruned) or not _recently_spoke

    example_full = character_example_dialogue_for_prompt(
        character,
        user=user,
        world=world,
        max_chars=900,
    )
    example_block_full = ""
    example_block_pruned = ""
    if example_full:
        example_block_full = (
            "\n**Example dialogue (voice reference - do not copy verbatim):**\n"
            f"{example_full}\n"
        )
    if not use_full_example:
        anchor = character_example_dialogue_for_prompt(
            character,
            user=user,
            world=world,
            voice_anchor_only=True,
        )
        if anchor:
            example_block_pruned = f"\n**Voice:** {anchor}\n"

    extra = ("\n" + "\n".join(profile_bits)) if profile_bits else ""
    world_field_lines = _world_fields_prompt_lines(character, ctx)

    systems = ctx.get("systems") or {}
    use_inventory = bool(ctx.get("use_inventory", True))
    inventory_enabled = use_inventory and systems.get("inventory", True) is not False
    inv_full = (
        format_inventory_for_prompt(character.get("state", {}).get("inventory") or [], max_chars=320)
        if inventory_enabled
        else "suppressed (inventory system disabled)"
    )
    inv_pruned = (
        format_inventory_for_prompt(character.get("state", {}).get("inventory") or [], max_chars=200)
        if inventory_enabled
        else "suppressed (inventory system disabled)"
    )

    is_npc_profile = not is_session_player(character, ctx)

    if turn_count == 0 and not force_pruned:
        # --- Init-turn character profile ---
        lines = [f"## {character['name']}{extra}"]
        if vitals_line:
            lines.append(vitals_line)
        appearance = _expand_profile_text(character.get('appearance', ''))
        if appearance:
            lines.append(f"**Appearance:** {appearance}")
        if inv_full and inv_full != "suppressed for this RP style":
            lines.append(f"**Inventory:** {inv_full}")
        lines.extend(world_field_lines)
        goals = ", ".join(character.get('goals', []))
        if goals:
            lines.append(f"**Goals:** {goals}")
        psychology = _expand_profile_text(
            character.get('psychology_and_rp') or character.get('personality') or ''
        )
        if psychology:
            lines.append(f"**Psychology:** {psychology}")
        speech = _expand_profile_text(character.get('speech_style') or '')
        if speech:
            lines.append(f"**Speech Style:** {speech}")
        if base_techniques != 'none':
            lines.append(f"**Base Techniques:** {base_techniques}")
        if unlocked_techniques != 'none':
            lines.append(f"**Unlocked Techniques:** {unlocked_techniques}")
        if example_block_full and not is_npc_profile:
            lines.append(example_block_full)
        return "\n".join(lines)
    else:
        # --- Pruned character profile ---
        lines = [f"## {character['name']}"]
        if vitals_line:
            lines.append(vitals_line)
        appearance = _expand_profile_text(character.get("appearance", ""))
        if appearance:
            lines.append(f"**Appearance:** {appearance}")
        if inv_pruned and inv_pruned != "suppressed for this RP style":
            lines.append(f"**Inventory:** {inv_pruned}")
        lines.extend(world_field_lines)
        combat_b = _expand_profile_text(character.get("combat_behavior") or "")
        if combat_b:
            if len(combat_b) > 240:
                combat_b = combat_b[:237].rstrip() + "…"
            lines.append(f"**Combat behavior:** {combat_b}")
        if base_techniques != 'none':
            lines.append(f"**Base Techniques:** {base_techniques}")
        if unlocked_techniques != 'none':
            lines.append(f"**Unlocked Techniques:** {unlocked_techniques}")
        goals = ", ".join(character.get("goals") or [])
        if goals:
            lines.append(f"**Goals:** {goals}")
        speech = _expand_profile_text(character.get("speech_style") or "")
        if speech:
            lines.append(f"**Speech Style:** {speech}")
        stance = _character_scene_stance_line(character, ctx)
        if stance:
            lines.append(f"**Scene stance:** {stance}")
        psych = _expand_profile_text(
            character.get("psychology_and_rp") or character.get("personality") or ""
        )
        if psych:
            if len(psych) > 420:
                psych = psych[:417].rstrip() + "…"
            lines.append(f"**Psychology:** {psych}")
        if not is_npc_profile:
            if use_full_example and example_block_full:
                lines.append(example_block_full)
            elif example_block_pruned:
                lines.append(example_block_pruned)
        return "\n".join(lines)


def _build_combat_status_block(context, characters=None):
    from engine.combat_state import build_combat_status_block

    return build_combat_status_block(context, characters)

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

def _names_match_fuzzy(a: str, b: str) -> bool:
    """Loose name match for relationship/enemy keys vs roster display names."""
    x = str(a or "").strip().lower()
    y = str(b or "").strip().lower()
    if not x or not y:
        return False
    if x == y:
        return True
    return x in y or y in x


def _character_present_in_scene(name: str, scene_chars: list) -> bool:
    return any(_names_match_fuzzy(name, str(c.get("name") or "")) for c in scene_chars if isinstance(c, dict))


def _build_scene_social_map(context: dict) -> str:
    """
    Social edges among everyone in the scene (PC + NPCs), from card relationships,
    enemies lists, and cross-references. Used by NPC intent and narrator prompts.
    """
    scene_chars = [c for c in (context.get("characters") or []) if isinstance(c, dict)]
    if not scene_chars:
        return "No characters in scene."
    ut = context.get("user_character") or ""
    pc = get_active_character(context, ut)
    lines: list[str] = []

    for char in scene_chars:
        cname = str(char.get("name") or "Unknown").strip()
        bits: list[str] = []

        for target, rel in (char.get("state") or {}).get("relationships", {}).items():
            t = str(target or "").strip()
            if not t:
                continue
            if _character_present_in_scene(t, scene_chars):
                backstory = resolve_relationship_backstory(char, t)
                bits.append(format_edge_with_backstory(t, str(rel or "").strip(), backstory))

        for enemy in char.get("enemies") or []:
            en = str(enemy or "").strip()
            if not en:
                continue
            if _character_present_in_scene(en, scene_chars):
                bits.append(f"{en} (declared enemy)")
            elif pc and not character_matches_user_token(char, ut):
                if _names_match_fuzzy(en, str(pc.get("name") or "")):
                    bits.append(f"{pc.get('name')} (declared enemy - player)")

        if pc and not character_matches_user_token(char, ut):
            pc_name = str(pc.get("name") or "Player")
            for enemy in pc.get("enemies") or []:
                if _names_match_fuzzy(enemy, cname):
                    bits.append(f"toward {pc_name}: enemy (player declared)")
            for target, rel in (pc.get("state") or {}).get("relationships", {}).items():
                if _names_match_fuzzy(target, cname):
                    backstory = resolve_relationship_backstory(pc, cname)
                    bits.append(
                        "toward "
                        + format_edge_with_backstory(pc_name, str(rel or "").strip(), backstory)
                    )

        if bits:
            deduped = list(dict.fromkeys(bits))
            lines.append(f"- {cname}: " + "; ".join(deduped))

    if not lines:
        return "No established relationships in scene data - infer hostility from psychology, goals, and world lore."
    return "\n".join(lines)


def _character_scene_stance_line(character: dict, context: dict) -> str:
    """One-line stance summary for pruned narrator profiles (keeps hostility visible)."""
    scene_chars = [c for c in (context.get("characters") or []) if isinstance(c, dict)]
    name = str(character.get("name") or "").strip()
    if not name:
        return ""
    ut = context.get("user_character") or ""
    pc = get_active_character(context, ut)
    bits: list[str] = []
    for target, rel in (character.get("state") or {}).get("relationships", {}).items():
        if _character_present_in_scene(target, scene_chars):
            bits.append(f"{target} ({rel})")
    for enemy in character.get("enemies") or []:
        if _character_present_in_scene(enemy, scene_chars):
            bits.append(f"{enemy} (enemy)")
        elif pc and _names_match_fuzzy(enemy, str(pc.get("name") or "")):
            bits.append(f"{pc.get('name')} (enemy)")
    if pc and not character_matches_user_token(character, ut):
        for enemy in pc.get("enemies") or []:
            if _names_match_fuzzy(enemy, name):
                bits.append(f"player {pc.get('name')} is hostile")
    return "; ".join(bits[:4])


def normalize_intent_plan(parsed: dict) -> dict:
    """
    Intent is a planner only: action + beat + target. Drop legacy dialogue keys.
    """
    if not isinstance(parsed, dict):
        return parsed
    for name, dec in parsed.items():
        if name == "environment_event" or not isinstance(dec, dict):
            continue
        dec.pop("dialogue", None)
        legacy = str(dec.pop("speech", None) or dec.pop("line", None) or "").strip()
        beat = str(dec.get("beat") or "").strip()
        if not beat and legacy:
            beat = f"Communicates in character (planner note: {legacy[:200]})"
        if beat:
            dec["beat"] = beat
    return parsed


def format_npc_decisions_for_narrator(parsed: dict) -> str:
    """
    Narrator-facing plan: physical action, rhetorical beat (no quoted lines), target.
    """
    if not parsed or not isinstance(parsed, dict):
        return ""
    lines: list[str] = []
    env = parsed.get("environment_event")
    if env and str(env).strip() not in ("", "..."):
        lines.append(f"ENV: {str(env).strip()}")
    for name, dec in parsed.items():
        if name == "environment_event" or not isinstance(dec, dict):
            continue
        action = str(dec.get("action") or "").strip()
        beat = str(dec.get("beat") or "").strip()
        target = str(dec.get("target") or "").strip()
        parts: list[str] = []
        if action:
            parts.append(f"DO {action}")
        if beat:
            parts.append(f"BEAT {beat}")
        if target:
            parts.append(f"AT {target}")
        if parts:
            lines.append(f"- {name}: " + " | ".join(parts))
    return "\n".join(lines)


def _build_decision_history_block(
    context: dict,
    user_cn: str,
    *,
    max_turns: int = 3,
    max_chars: int = 2400,
) -> str:
    """
    Last few turns for the intent model (2 user + 2 narrator lines minimum when available).
    Bounded so cheap local models stay anchored without dumping full session history.
    """
    hist = context.get("history") or []
    if not hist:
        return ""

    from engine.authoring import expand_dialogue_placeholders as _expand_dp
    from engine.turn_history import history_entry_content, history_entry_role

    world_nm = getattr(context.get("state_manager"), "world_name", "") or ""
    target_nm = str(context.get("target_character_name") or "").strip()
    max_entries = max(2, int(max_turns) * 2)
    tail = hist[-max_entries:]
    if not tail:
        return ""

    start = len(hist) - len(tail)
    expanded: list[str] = []
    for offset, raw in enumerate(tail):
        idx = start + offset
        role = history_entry_role(raw, index=idx)
        char_name = target_nm if role != "player" else ""
        expanded.append(
            _expand_dp(
                history_entry_content(raw, index=idx),
                user=user_cn,
                character_name=char_name,
                world=world_nm,
            )
        )

    lines: list[str] = []
    pairs: list[tuple[str, str]] = []
    for i in range(0, len(expanded), 2):
        pairs.append((expanded[i], expanded[i + 1] if i + 1 < len(expanded) else ""))
    for idx, (player_line, scene_line) in enumerate(pairs):
        if idx == len(pairs) - 1:
            label = "most recent"
        elif idx == len(pairs) - 2:
            label = "previous"
        else:
            label = f"{len(pairs) - idx} turns ago"
        lines.append(f"--- {label} ---")
        lines.append(f"{user_cn}: {player_line}")
        if scene_line:
            lines.append(f"Scene: {scene_line}")

    while lines and len("\n".join(lines)) > max_chars:
        if len(lines) <= 3:
            lines[0] = lines[0][: max(0, max_chars - 80)] + "…"
            break
        lines = lines[3:]

    body = "\n".join(lines).strip()
    if not body:
        return ""
    return f"<recent_history>\n{body}\n</recent_history>\n\n"


def _witnessed_memory_lines_for_npc(
    context: dict,
    npc_name: str,
    user_input: str,
    *,
    limit: int = 3,
) -> str:
    """Episodic hits this NPC personally witnessed (intent stage only)."""
    if bool(context.get("memory_isolated")):
        return ""
    name = str(npc_name or "").strip()
    if not name:
        return ""
    try:
        from engine.memory_retrieval import retrieve_witnessed_episodic
        from engine.memory_store import resolve_memory_event_id

        session_id = resolve_memory_event_id(context)
        if not session_id:
            return ""
        scene = str(context.get("scene") or "").strip()
        query = str(user_input or "").strip()
        if scene and query:
            query = f"{query} {scene}"
        elif scene:
            query = scene
        if not query:
            return ""
        sm_cfg = getattr(context.get("state_manager"), "config", None)
        hits = retrieve_witnessed_episodic(
            query,
            session_id,
            name,
            limit=limit,
            config=sm_cfg,
        )
    except Exception:
        return ""

    lines: list[str] = []
    for row in hits:
        content = str(row.get("content") or "").strip().replace("\n", " ")[:220]
        if not content:
            continue
        lines.append(f"- Turn {row.get('turn_number', 0)}: {content}")
    if not lines:
        return ""
    return "**Witnessed memory:**\n" + "\n".join(lines)


def build_decision_prompt(context, user_input):
    npcs = []
    for c in context["characters"]:
        if is_session_player(c, context):
            continue
        npcs.append(c)

    npcs.sort(key=lambda x: x["name"].lower())

    if not npcs:
        return ""

    social_map = _build_scene_social_map(context)
    user_cn = user_character_label_for_prompt(context)

    npc_blocks = []
    for npc in npcs:
        lines = [f"## {npc['name']}"]
        goals = ", ".join(npc.get("goals", []))
        if goals:
            lines.append(f"**Goals:** {goals}")
        enemies = ", ".join(npc.get("enemies", []))
        if enemies:
            lines.append(f"**Enemies:** {enemies}")
        from engine.authoring import expand_dialogue_placeholders as _expand_dp

        npc_name = str(npc.get("name") or "")
        world_nm = getattr(context.get("state_manager"), "world_name", "") or ""
        psychology = _expand_dp(
            (npc.get("psychology_and_rp") or npc.get("personality") or "").strip(),
            user=user_cn,
            character_name=npc_name,
            world=world_nm,
        )
        if psychology:
            lines.append(f"**Psychology:** {psychology}")
        combat_b = _expand_dp(
            (npc.get("combat_behavior") or "").strip(),
            user=user_cn,
            character_name=npc_name,
            world=world_nm,
        )
        if combat_b:
            lines.append(f"**Combat Behavior:** {combat_b}")
        base_techniques = ", ".join(npc.get("base_techniques", []))
        unlocked_techniques = ", ".join(npc.get("state", {}).get("unlocked_techniques", []))
        techs = ", ".join(filter(None, [base_techniques, unlocked_techniques]))
        if techs:
            lines.append(f"**Available Techniques:** {techs}")
        from engine.authoring import character_voice_cues_for_intent

        voice_cues = character_voice_cues_for_intent(
            npc,
            user=user_cn,
            world=world_nm,
        )
        if voice_cues:
            lines.append(f"**Voice cues (planning):** {voice_cues}")
        witnessed = _witnessed_memory_lines_for_npc(context, npc_name, user_input)
        if witnessed:
            lines.append(witnessed)
        npc_blocks.append("\n".join(lines))

    npc_text = "\n\n".join(npc_blocks)
    npc_names = [c["name"] for c in npcs]

    combat_status_text = _build_combat_status_block(context, context["characters"])

    json_template = "{{\n  \"environment_event\": \"...\",\n" + ",\n".join([
        f'  "{name}": {{\n    "action": "...",\n    "beat": "...",\n    "target": "..."\n  }}'
        for name in npc_names
    ]) + "\n}}"

    history_block = _build_decision_history_block(context, user_cn)

    ooc_note = str(context.get("_player_ooc") or "").strip()
    player_directive_block = ""
    if ooc_note:
        from engine.user_input_segments import _escape_xml_text as _esc_ooc

        player_directive_block = (
            "<player_directive>\n"
            "PRIORITY: Obey this out-of-character instruction when planning NPC beats. "
            "It is not in-world dialogue.\n"
            f"{_esc_ooc(ooc_note)}\n"
            "</player_directive>\n\n"
        )

    return f"""<scene>
{context["scene"]}
</scene>

{MESSAGE_FORMAT_PROMPT_BLOCK}
{history_block}<user_action>
{format_user_action_for_prompt(user_cn, user_input)}
</user_action>

{player_directive_block}<social_map>
{social_map}
</social_map>

<npcs>
{npc_text}
</npcs>

{combat_status_text}

[RELATIONSHIP INSTRUCTIONS]
- OBEY <social_map> and each NPC's **Enemies** / **Psychology**. Marked enemies stay hostile (wary, contemptuous, combative) - not polite small talk.
- Do not treat the player ({user_cn}) as a friend unless <social_map> or psychology explicitly supports it.
- Do not attack allies/family/friends unless Goals/Psychology demand betrayal.
- CHECK COMBAT STATE: If any character has taken damage or used energy, the scene is in COMBAT. NPCs must act tactically.
- TARGETING: If a character has the 'Incapacitated' condition, they are DEFEATED. NPCs must stop attacking them and pivot to the next enemy or check on allies.
- PROGRESSION: Do not repeat 'approaching' or 'closing in' for multiple turns. If an NPC was 'closing in' last turn, they MUST land their strike or perform their technique this turn.
- BEAT (required): One plain-language note for the narrator — what this NPC should communicate and why given the situation (tone, subtext, stakes). No quoted lines, no dialogue field.
- ANTI-LOOP: Read <recent_history> when present. Do not repeat the same physical action or rhetorical beat from a prior turn.
- If <player_directive> is present, obey it when assigning who acts / speaks this turn.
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


def is_session_player(character: Optional[dict], context: Optional[dict] = None) -> bool:
    """True when this roster row is the human player, not an NPC."""
    if not isinstance(character, dict):
        return False
    if character.get("is_player"):
        return True
    ctx = context or {}
    ut = str(ctx.get("user_character") or "").strip()
    if ut and character_matches_user_token(character, ut):
        return True
    pid = str(ctx.get("persona_id") or "").strip()
    if pid and character_matches_user_token(character, pid):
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


def _defeated_npcs(context: dict) -> list:
    from engine.combat_state import is_defeated

    out = []
    ut = context.get("user_character") or ""
    for c in (context.get("characters") or []):
        if character_matches_user_token(c, ut):
            continue
        if is_defeated(c):
            out.append(c)
    return out


def _eligible_npcs(context: dict) -> list:
    from engine.combat_state import is_defeated

    out = []
    for c in (context.get("characters") or []):
        if is_session_player(c, context):
            continue
        if is_defeated(c):
            continue
        out.append(c)
    return out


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


def _build_turn_retrieval_plan(context: dict, user_input: str, npc_decisions: str, active_sorted: list, parsed_intent=None) -> dict:
    """
    Build one normalized retrieval plan shared by all retrieval lanes.

    This avoids re-deriving slightly different queries for RAG, NCE, memory,
    recall, and dialogue bank on the same turn.
    """
    scene_text = str(context.get("scene") or "").strip()
    user_text = str(user_input or "").strip()
    npc_text = str(npc_decisions or "").strip()
    from engine.turn_history import history_entry_content

    history_tail = " ".join(
        history_entry_content(h, index=i)
        for i, h in enumerate((context.get("history") or [])[-4:])
        if history_entry_content(h, index=i)
    )
    roster_names = " ".join(
        str(c.get("name") or "").strip() for c in (active_sorted or []) if isinstance(c, dict) and c.get("name")
    )
    intent_extras: list[str] = []
    if parsed_intent:
        from engine.nce.intent_prefetch import extract_intent_retrieval_tokens

        intent_extras = extract_intent_retrieval_tokens(parsed_intent)
    primary_query = " ".join(part for part in [user_text, scene_text, npc_text, *intent_extras] if part).strip()
    recall_query = " ".join(part for part in [primary_query, roster_names] if part).strip()
    memory_query = " ".join(part for part in [recall_query, history_tail] if part).strip()
    nce_extras = [t for t in [user_text, npc_text, roster_names, *intent_extras] if t]
    return {
        "primary_query": primary_query,
        "recall_query": recall_query or primary_query,
        "memory_query": memory_query or primary_query,
        "nce_extras": nce_extras,
        "intent_extras": intent_extras,
    }


# Attribute categories suppressed from the deterministic state block because they are
# already rendered elsewhere (character profile block) or are noisy shim data.
_SUPPRESSED_ATTR_CATEGORIES = frozenset({"profile", "legacy", "world", "procedural_rule"})


def _build_deterministic_state_block(context) -> str:
    """Bulk-fetch active character attributes from the DB for the prompt state block."""
    if bool(context.get("memory_isolated")):
        return "Isolated session - no shared state graph."
    chars = context.get("characters") or []
    session_id = context.get("memory_session_id")
    te = context.get("token_economy") or {}
    max_chars = int(te.get("max_state_chars") or 3000)

    agendas_by_name: dict = {}
    if get_active_agendas and session_id:
        agendas = get_active_agendas(session_id)
        for a in agendas:
            agendas_by_name.setdefault(a['entity_name'], []).append(a)

    char_names = [c.get("name") for c in chars if c.get("name")]
    name_to_eid = get_entity_ids_by_names(char_names) if char_names else {}
    eid_list = list(name_to_eid.values())
    all_attrs = resolve_entity_attributes_for_context(eid_list, context) if eid_list else {}

    lines: list[str] = []
    for c in chars:
        name = c.get("name")
        eid = name_to_eid.get(name)
        if not eid:
            continue

        attrs = filter_attributes_for_prompt(all_attrs.get(eid, {}))

        categories: dict[str, dict[str, object]] = {}
        for key, val in attrs.items():
            prefix = key.split(".", 1)[0] if "." in key else "misc"
            if prefix in _SUPPRESSED_ATTR_CATEGORIES:
                continue
            short_key = key.split(".", 1)[1] if "." in key else key
            categories.setdefault(prefix, {})[short_key] = val

        parts: list[str] = []
        for cat in sorted(categories.keys()):
            kvs = categories[cat]
            rendered = ", ".join(f"{k}={v}" for k, v in kvs.items())
            parts.append(f"[{cat}] {rendered}")

        attr_str = " | ".join(parts)

        char_agendas = agendas_by_name.get(name, [])
        for a in char_agendas:
            block_txt = f" (Blocked: {a['blocking_condition']})" if a.get('blocking_condition') else ""
            agenda_str = f"Agenda: {a['goal']} (Progress: {a['progress']}){block_txt}"
            attr_str += f" | {agenda_str}"

        if get_entity_voice:
            voice = get_entity_voice(eid)
            if voice:
                voice_str = f"Voice [Verbosity={voice.get('verbosity')}, Formality={voice.get('formality')}, Directness={voice.get('directness')}]"
                if voice.get('characteristic'): voice_str += f" Traits: {voice.get('characteristic')}."
                if voice.get('emotional_tell'): voice_str += f" Under stress: {voice.get('emotional_tell')}."
                if voice.get('avoids'): voice_str += f" Avoids: {voice.get('avoids')}."
                attr_str += f"\n  - {voice_str}"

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
        return "Isolated session - no shared relations."
    session_id = context.get("memory_session_id")
    rels = get_active_relations(session_id, context)
    if not rels:
        return "No active relations tracked."
    
    lines = []
    for r in rels:
        lines.append(f"{r['subject']} -> {r['object']}: {r['predicate']} (strength={r['strength']}, valence={r['valence']})")
    
    return "\n".join(lines)

def build_prompt(context, user_input, npc_decisions="", tier=None):
    apply_token_budget(context)
    _pb_t0 = time.monotonic()
    _pb_last = _pb_t0
    _pb_ms: dict = {}

    def _pb_tick(label: str) -> None:
        nonlocal _pb_last
        now = time.monotonic()
        _pb_ms[label] = int((now - _pb_last) * 1000)
        _pb_last = now

    state = context["state_manager"]
    active = context["characters"]
    active_sorted = _sort_scene_characters(active)
    te = context.get("token_economy") or {}
    wrmc = te.get("world_rules_max_chars")
    wrmc_i = int(wrmc) if wrmc is not None else None
    force_pruned = bool(te.get("always_pruned_character_profiles"))
    tech_cap = te.get("technique_text_max_chars")
    tech_cap_i = int(tech_cap) if tech_cap is not None else None
    waterfall = None
    _budget = _load_budget()
    if _budget is not None:
        try:
            from engine.prompt_budget import WaterfallSettings, allocate, measure_tier1_for_waterfall

            hist_cap = int(getattr(_budget, "waterfall_tier1_history_chars", 2000) or 2000)
            hist_turns = min(int(context.get("max_his_size", 5) or 5), 4)
            tier1_chars = measure_tier1_for_waterfall(
                [context.get("scene"), user_input, npc_decisions],
                context.get("history") or [],
                max_history_turns=hist_turns,
                max_history_chars=hist_cap,
            )
            waterfall = allocate(
                WaterfallSettings.from_token_budget(_budget),
                tier1_chars,
                technique_ceiling=tech_cap_i,
            )
            if waterfall.technique_budget > 0:
                tech_cap_i = min(tech_cap_i or waterfall.technique_budget, waterfall.technique_budget)
                wf_rag = int(waterfall.technique_budget)
                existing_rag = te.get("rag_max_chars")
                if existing_rag is None or int(existing_rag) > wf_rag:
                    te["rag_max_chars"] = wf_rag
            if waterfall.memory_budget > 0:
                te["memory_context_max_chars"] = int(waterfall.memory_budget)
            context["token_economy"] = te
        except Exception as ex:
            waterfall = None
            context["_waterfall_error"] = str(ex)

    turn_count = context.get("turn_count", 0)
    scene_social_map = _build_scene_social_map(context)
    item_catalog = getattr(state, "items_catalog", None) or {}
    for c in active_sorted:
        ensure_state_inventory(c, item_catalog)
    char_names = [c.get("name") for c in active_sorted if c.get("name")]
    name_to_eid = get_entity_ids_by_names(char_names) if char_names else {}
    eid_list = list(name_to_eid.values())
    char_attrs_by_eid = resolve_entity_attributes_for_context(eid_list, context) if eid_list else {}
    char_locations = collect_scene_character_locations(active_sorted, name_to_eid, char_attrs_by_eid)
    parent_map = {} if bool(context.get("memory_isolated")) else get_location_parent_map()
    session_snapshot_text = build_session_snapshot_text(
        context.get("scene", ""),
        active_sorted,
        char_locations,
        parent_map,
    )
    char_text = "\n\n".join(
        [
            _char_to_narrator_block(
                c,
                turn_count,
                context,
                force_pruned=force_pruned,
                entity_attrs=char_attrs_by_eid.get(name_to_eid.get(c.get("name"))),
            )
            for c in active_sorted
        ]
    )
    _pb_tick("profiles_ms")
    parsed_intent = context.get("_parsed_intent")
    retrieval_plan = _build_turn_retrieval_plan(
        context, user_input, npc_decisions, active_sorted, parsed_intent=parsed_intent
    )

    forced_nce_ids: list = []
    intent_prefetch_debug: dict = {}
    nce_engine = getattr(state, "nce", None)
    if parsed_intent and nce_engine is not None:
        from engine.nce.intent_prefetch import resolve_forced_nce_entry_ids

        forced_nce_ids, intent_prefetch_debug = resolve_forced_nce_entry_ids(
            nce_engine,
            retrieval_plan.get("intent_extras") or [],
            techniques=getattr(state, "techniques", None) or {},
        )
    from engine.nce.session_overrides import muted_entry_ids as _nce_muted_ids

    muted_nce_ids = sorted(_nce_muted_ids(context))
    context["_last_intent_prefetch_debug"] = intent_prefetch_debug
    context["_nce_forced_entry_ids"] = forced_nce_ids

    mechanics_block = ""

    # --- Episodic memory first (donate unused budget to NCE via reallocate) ---
    world_text = ""
    retrieval_query = retrieval_plan["primary_query"]
    user_char = get_active_character(context, context.get("user_character", ""))
    allowed_for_user = []
    if user_char:
        allowed_for_user = user_char.get("base_techniques", []) + user_char.get("state", {}).get("unlocked_techniques", [])

    _uc_token = context.get("user_character") or ""
    scene_npcs = []
    for c in active_sorted:
        if character_matches_user_token(c, _uc_token):
            continue
        scene_npcs.append(c)
    active_npc_ids = _dialogue_bank_active_ids(scene_npcs, getattr(state, "characters", None))
    dpr_mode = str(context.get("_dpr_mode") or "").strip().lower()
    if not dpr_mode:
        dpr_mode = "combat" if context.get("combat_active") or context.get("_combat_technique_turn") else "social"
    inferred_state = "combat" if dpr_mode == "combat" else "downtime"
    selected_tier = "tier2" if dpr_mode == "combat" else "tier3"

    _dialogue_economy = dict(te or {})
    _existing_dlg_cap = _dialogue_economy.get("dialogue_bank_max_chars")
    _fallback_dlg_cap = int(_existing_dlg_cap) if _existing_dlg_cap is not None else 600
    _wf_dlg_cap = _fallback_dlg_cap
    if waterfall is not None and getattr(waterfall, "dialogue_reserved", None) is not None:
        _wf_dlg_cap = int(getattr(waterfall, "dialogue_reserved"))
    if _existing_dlg_cap is None or int(_existing_dlg_cap) > _wf_dlg_cap:
        _dialogue_economy["dialogue_bank_max_chars"] = _wf_dlg_cap

    _mem_session = (context.get("memory_session_id") or "").strip()
    _mem_k = te.get("memory_top_k")
    _mem_k_i = int(_mem_k) if _mem_k is not None else 5

    _mem_hits: list = []
    _mem_broaden_dbg: dict = {}
    _injectable: dict = {}
    if not bool(context.get("memory_isolated")):
        from engine.memory_retrieval import (
            broaden_memory_query,
            filter_episodic_hits_for_prompt,
            retrieve_memory_context,
        )
        from engine.memory_store import resolve_memory_event_id

        _mem_sid_int = resolve_memory_event_id(context)
        _active_names = [c.get("name") for c in active_sorted if c.get("name")] or None
        _mem_query = retrieval_plan["memory_query"]

        _mem_hits = retrieve_memory_context(
            query=_mem_query,
            session_id=_mem_sid_int,
            active_entity_names=_active_names,
            limit_per_source=_mem_k_i,
            total_limit=max(_mem_k_i, 5),
            include_graph=False,
            config=getattr(state, "config", None),
        )

        _injectable = filter_episodic_hits_for_prompt(_mem_hits)
        if te.get("memory_broaden_once") and not _injectable:
            _broad_q = broaden_memory_query(retrieval_plan)
            if _broad_q and _broad_q != str(_mem_query or "").strip():
                _hit_count_before = len(_mem_hits)
                _second = retrieve_memory_context(
                    query=_broad_q,
                    session_id=_mem_sid_int,
                    active_entity_names=_active_names,
                    limit_per_source=_mem_k_i,
                    total_limit=max(_mem_k_i, 5),
                    include_graph=False,
                    config=getattr(state, "config", None),
                )
                _second_injectable = filter_episodic_hits_for_prompt(_second)
                _mem_broaden_dbg = {
                    "broadened": True,
                    "broaden_reason": "empty_after_filter",
                    "query_preview_before": str(_mem_query or "")[:160],
                    "query_preview_after": str(_broad_q or "")[:160],
                    "hit_count_before": _hit_count_before,
                }
                if _second_injectable:
                    _mem_hits = _second
                    _injectable = _second_injectable

    if _injectable:
        _epi_lines = [
            f"- Turn {turn_no}: {_injectable[turn_no]['content'][:220]}"
            for turn_no in sorted(_injectable.keys())
        ]
        memory_block = "<memory_context>\n[EPISODIC]\n" + "\n".join(_epi_lines) + "\n</memory_context>\n"
    else:
        memory_block = ""

    _mem_char_cap = te.get("memory_context_max_chars")
    if _mem_char_cap is not None and (memory_block or "").strip():
        memory_block = _clamp_plain_text(memory_block, int(_mem_char_cap))

    mech_proc_extra = ""
    mem_dbg = {
        "mode": "hybrid",
        "session_id": _mem_session,
        "query_preview": str(
            (_mem_broaden_dbg.get("query_preview_after") if _mem_broaden_dbg.get("broadened") else None)
            or retrieval_plan.get("memory_query")
            or ""
        )[:160],
        "hit_count": len(_mem_hits),
        "bm25_hits": len(_mem_hits),  # legacy key kept for older diagnostics consumers
        "hits": [
            {
                "id": r.get("id"),
                "turn_number": r.get("turn_number"),
                "type": r.get("type"),
                "source": r.get("source"),
                "snippet": str(r.get("content") or "").strip().replace("\n", " ")[:180],
            }
            for r in _mem_hits[:12]
            if str(r.get("content") or "").strip()
        ],
    }
    if _mem_broaden_dbg:
        mem_dbg.update(_mem_broaden_dbg)
    context["_last_memory_retrieval_debug"] = mem_dbg
    if (mech_proc_extra or "").strip():
        mechanics_block = (mechanics_block or "").rstrip() + "\n\n" + mech_proc_extra.strip()

    # Donate unused memory budget into NCE before packing lore.
    if waterfall is not None:
        try:
            from engine.prompt_budget import reallocate_unused

            reallocate_unused(
                waterfall,
                nce_used=0,
                memory_used=len(memory_block or ""),
                favor="nce",
            )
            if waterfall.memory_budget > 0:
                te["memory_context_max_chars"] = int(waterfall.memory_budget)
            context["token_economy"] = te
            context["_last_waterfall_debug"] = waterfall.to_debug()
        except Exception as ex:
            context["_waterfall_realloc_error"] = str(ex)

    recall_block = ""
    recall_limit = int(te.get("recall_top_k") or 3)
    # Gate session recall: only fill gaps when injectable episodic is thin.
    if _mem_session and recall_limit > 0 and len(_injectable) < 2:
        recall_hits = search_session_turns(
            _mem_session, retrieval_plan["recall_query"], limit=recall_limit
        )
        context["_last_recall_debug"] = {
            "session_id": _mem_session,
            "query_preview": str(retrieval_plan.get("recall_query") or "")[:160],
            "hit_count": len(recall_hits),
            "hits": len(recall_hits),  # legacy count key
            "limit": recall_limit,
            "selected": [
                {
                    "turn_number": int(r.get("turn_no") or 0),
                    "snippet": str(r.get("snippet") or "").replace("\n", " ").strip()[:180],
                }
                for r in recall_hits
                if str(r.get("snippet") or "").strip()
            ],
        }
        if recall_hits:
            recall_lines = []
            for r in recall_hits:
                turn_no = int(r.get("turn_no") or 0)
                snippet = str(r.get("snippet") or "").replace("\n", " ").strip()
                if snippet:
                    recall_lines.append(f"- Turn {turn_no}: {snippet[:260]}")
            if recall_lines:
                recall_block = (
                    "<recall_context>\n[SESSION_RECALL]\n"
                    + "\n".join(recall_lines)
                    + "\n</recall_context>\n"
                )
    else:
        context["_last_recall_debug"] = {
            "session_id": _mem_session,
            "query_preview": str(retrieval_plan.get("recall_query") or "")[:160],
            "hit_count": 0,
            "hits": 0,
            "limit": recall_limit,
            "selected": [],
            "skipped": True,
            "reason": (
                "no_session"
                if not _mem_session
                else ("recall_disabled" if recall_limit <= 0 else "episodic_sufficient")
            ),
        }

    _pb_tick("memory_ms")

    # --- Retrieval (RAG + NCE + dialogue bank) ---
    rag_k = te.get("rag_top_k")
    rag_mc = te.get("rag_max_chars")
    nce_budget_chars = int(waterfall.nce_budget) if waterfall and waterfall.nce_budget > 0 else None
    # NCE packs by estimated tokens, the waterfall allocates characters.
    from engine.prompt_budget import chars_to_tokens

    nce_budget_tokens = chars_to_tokens(nce_budget_chars)
    if hasattr(state, "run_retrieval_bundle"):
        try:
            retrieval_bundle = state.run_retrieval_bundle(
                query_text=retrieval_query,
                allowed_techniques=allowed_for_user,
                rag_top_k=int(rag_k) if rag_k is not None else None,
                rag_max_chars=int(rag_mc) if rag_mc is not None else None,
                active_ids=active_npc_ids,
                dialogue_state=inferred_state,
                dialogue_tier=selected_tier,
                dialogue_economy=_dialogue_economy,
                history=context.get("history") or [],
                scene=context.get("scene") or "",
                extras=retrieval_plan["nce_extras"],
                active_state=context.get("nce_active") or [],
                nce_budget_tokens=nce_budget_tokens,
                forced_entry_ids=forced_nce_ids or None,
                muted_entry_ids=muted_nce_ids or None,
            )
        except Exception as ex:
            retrieval_bundle = {
                "retrieved": [],
                "retrieval_debug": {},
                "nce_result": None,
                "exchanges": [],
                "dialogue_debug": {},
            }
            context["_last_nce_debug"] = {"path": "nce", "error": str(ex)}
    else:
        # Legacy / partial state managers: every lane is optional here, so a
        # missing method degrades that lane instead of killing the turn.
        def _lane(method_name: str, default, **kwargs):
            fn = getattr(state, method_name, None)
            if not callable(fn):
                return default
            try:
                return fn(**kwargs)
            except Exception as ex:
                context.setdefault("_retrieval_lane_errors", {})[method_name] = str(ex)
                return default

        retrieval_bundle = {
            "retrieved": _lane(
                "retrieve_knowledge",
                [],
                query_text=retrieval_query,
                allowed_techniques=allowed_for_user,
                top_k=int(rag_k) if rag_k is not None else None,
                max_chars=int(rag_mc) if rag_mc is not None else None,
            ),
            "retrieval_debug": _lane("get_retrieval_debug", {}),
            "nce_result": _lane(
                "run_lore_context",
                None,
                history=context.get("history") or [],
                scene=context.get("scene") or "",
                extras=retrieval_plan["nce_extras"],
                active_state=context.get("nce_active") or [],
                max_token_budget=nce_budget_tokens,
                forced_entry_ids=forced_nce_ids or None,
                muted_entry_ids=muted_nce_ids or None,
            ),
            "exchanges": _lane(
                "select_dialogue_exchanges",
                [],
                active_ids=active_npc_ids,
                state=inferred_state,
                tier=selected_tier,
                query_text=retrieval_query,
                economy=_dialogue_economy,
            ),
            "dialogue_debug": _lane("get_dialogue_bank_debug", {}),
        }

    retrieved = retrieval_bundle.get("retrieved") or []
    retrieval_debug = retrieval_bundle.get("retrieval_debug") or {}
    exchanges = retrieval_bundle.get("exchanges") or []
    dialogue_debug = retrieval_bundle.get("dialogue_debug") or {}
    _nce_result = retrieval_bundle.get("nce_result")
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

    immediate_lore_text = ""
    if _nce_result is not None:
        _nce_debug = dict(getattr(_nce_result, "debug", {}) or {})
        _nce_debug["budget_chars"] = nce_budget_chars
        _nce_debug["budget_tokens"] = nce_budget_tokens
        context["_last_nce_debug"] = _nce_debug
        if getattr(_nce_result, "world_block", "").strip():
            world_text = _nce_result.world_block.strip()
        immediate_lore_text = str(getattr(_nce_result, "immediate_block", "") or "").strip()
        context["nce_active"] = list(getattr(_nce_result, "next_active", []) or [])
    elif "_last_nce_debug" not in context:
        context["_last_nce_debug"] = {"path": "nce", "reason": "engine_unavailable"}

    _pb_tick("retrieval_ms")
    standalone_world_text = (context.get("standalone_world_context") or "").strip()
    if standalone_world_text:
        world_text = standalone_world_text

    if wrmc_i is not None and (world_text or "").strip():
        world_text = _clamp_plain_text(world_text, wrmc_i)

    # --- Tier 2: ensemble dialogue examples (chemistry bank) -----------------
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
    if waterfall is not None:
        waterfall.tier2_used = len(ensemble_block)
        context["_last_waterfall_debug"] = waterfall.to_debug()
    else:
        context["_last_waterfall_debug"] = {
            "dialogue_reserved": _wf_dlg_cap,
            "tier2_dialogue_used": len(ensemble_block),
        }

    eligible = _eligible_npcs(context)
    defeated = _defeated_npcs(context)
    npc_names = [c["name"] for c in eligible if c.get("name")]
    npc_names.sort(key=str.lower)
    npc_string = ", ".join(npc_names) if npc_names else "None"
    solo_scene = not eligible
    defeated_block = ""
    if defeated:
        dnames = ", ".join(str(c.get("name") or "?") for c in defeated)
        defeated_block = (
            f"<defeated_npcs>\n"
            f"DOWN - must NOT speak or take voluntary actions: {dnames}\n"
            f"</defeated_npcs>\n\n"
        )
    all_npc_down = bool(defeated) and not eligible
    critical_directive = (
        "CRITICAL: Every NPC is DEFEATED this turn. Write NO NPC dialogue and NO voluntary NPC actions - only injury, silence, environment, or the player's consequences.\n"
        if all_npc_down
        else ""
    )
    intent_follow_rule = (
        "2. Execute <resolved_npc_actions> in your narration: DO (blocking), BEAT (what to communicate and why — no quoted lines), AT (target). "
        "Follow BEAT for rhetorical intent; write the actual spoken lines yourself using <voice_reference>."
    )
    npc_dialogue_rule = (
        "1. SOLO SCENE: no quoted dialogue; third-person narration only. Do not invent speaking NPCs.\n"
        if solo_scene
        else (
            "1. NPC lines must respond to the player's actual words in <user_action>, <scene_social_map>, and each NPC's psychology/goals - not generic interchangeable banter. Enemies stay in character (hostile, guarded, or lethal as appropriate).\n"
            "1b. When <voice_reference> is present, match each NPC's cadence and attitude from those samples — but write NEW lines for this turn; card examples are voice guides, not a teleprompter.\n"
        )
    )

    resolved_block = f"""<resolved_npc_actions>\n{npc_decisions}\n</resolved_npc_actions>""" if npc_decisions else ""

    combat_status_text = _build_combat_status_block(context, active_sorted)

    pinned_text = ""
    if context["important"]:
        pinned_text = "\n<pinned_memory>\n" + "\n".join(context["important"]) + "\n</pinned_memory>\n"

    world_name = getattr(state, "world_name", "") or ""
    user_cn = user_character_label_for_prompt(context)

    solo_scene_block = ""
    if solo_scene:
        solo_scene_block = (
            f"<solo_scene>\n"
            f"NO NPCs are in the scene roster. You are the narrator only.\n"
            f"- Write third-person prose only; do NOT use quotation marks for any speech.\n"
            f"- Do NOT invent speaking NPCs or put words in {user_cn}'s mouth.\n"
            f"- Advance via environment, memory, sensation, distant unquoted sounds, or consequences of the player's action.\n"
            f"- If someone must appear, describe them without quoted dialogue until they are added to the roster.\n"
            f"</solo_scene>\n\n"
        )

    from engine.authoring import build_npc_voice_reference_block

    scene_npcs_for_voice = [
        c for c in active_sorted
        if not character_matches_user_token(c, context.get("user_character") or "")
    ]
    voice_reference_block = build_npc_voice_reference_block(
        scene_npcs_for_voice,
        user=user_cn,
        world=world_name,
    )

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

    # Stable prefix first; volatile tail last (prompt cache).
    manifest = f"""<context_manifest>
format={ENGINE_USER_PROMPT_FORMAT}
world={world_name}
user_character={user_cn}
</context_manifest>

"""

    from engine.turn_history import (
        check_narration_repetition,
        format_role_tagged_history,
        select_pacing_directive,
    )
    from engine.narration_panels.splice import check_narration_chunk_brevity

    hist = format_role_tagged_history(
        context.get("history") or [],
        max_entries=context["max_his_size"],
        player_label=user_cn,
    )

    pacing_directive = ""
    last_narration = _last_narrator_narration_string(context.get("history") or [])
    brevity_hit = bool(last_narration) and check_narration_chunk_brevity(last_narration)
    if check_narration_repetition(context.get("history") or []) or brevity_hit:
        context["_force_narration_few_shot"] = True
        pacing_directive = select_pacing_directive(context)
        if brevity_hit:
            context["_narration_brevity_reprime"] = True
    else:
        context.pop("_force_narration_few_shot", None)
        context.pop("_narration_brevity_reprime", None)
    chrono_block = _chrono_prompt_block(context, user_input, npc_decisions)
    global_inv_block = _global_inventory_prompt_block(context)
    rp_style = str(context.get("rp_style") or "balanced").strip().lower()
    systems = context.get("systems") or {}
    if _use_dramatic_protocol(context):
        style_hint = (
            "Kinetic beats in prose: felt force, speed, and cursed-energy flavor - no SI units or "
            "SOUND/IMPACT placeholders. Mechanics are disabled; resolve action dramatically, not statistically."
        )
    elif systems.get("techniques", True) is False and systems.get("inventory", True) is False:
        style_hint = "Use social/emotional continuity first. Mechanics are disabled unless explicitly enabled."
    else:
        style_hint = "Balance narrative flow with mechanics when relevant."

    kinetic_directive = ""
    if _use_dramatic_protocol(context):
        kinetic_directive = (
            "10. Kinetic prose: never write literal *SOUND/IMPACT* or SI units (m/s, Newtons). "
            "Describe impact sounds and force in sensory language.\n"
        )

    prose_variety_rule = ""
    if _use_dramatic_protocol(context):
        prose_variety_rule = (
            "1c. Vary physical blocking every turn — do NOT copy sighs, posture, sweater, drumstick, "
            "or counter-lean beats verbatim from <history>. Match voice from <voice_reference> with fresh stage business.\n"
        )
    elif str(context.get("_dpr_mode") or "").strip().lower() != "combat":
        prose_variety_rule = (
            "1c. PROGRESSION: Do not repeat physical descriptions, room layouts, weather, or clothing from <history>. "
            "Each turn needs fresh blocking or a new beat. NPCs speak at most two sentences unless interrupted.\n"
        )

    regen_directive = ""
    regen_nonce = context.get("_regen_nonce")
    if regen_nonce is not None and str(regen_nonce).strip():
        regen_directive = (
            f"0b. REGENERATION nonce={regen_nonce}: Produce a materially different narration — new blocking, "
            "new sentence openings, different emphasis. Do not paraphrase a prior draft of this same turn.\n"
        )

    from engine.continuation import (
        continuation_directive_block,
        format_continuation_user_action,
        is_continuation_turn,
    )

    continuation_directive = ""
    if is_continuation_turn(context):
        continuation_directive = continuation_directive_block()
    user_action_block = (
        format_continuation_user_action(str(context.get("_continuation_anchor") or ""))
        if is_continuation_turn(context)
        else format_user_action_for_prompt(user_cn, user_input)
    )

    ooc_note = str(context.get("_player_ooc") or "").strip()
    player_directive_block = ""
    player_directive_rule = ""
    if ooc_note:
        from engine.user_input_segments import _escape_xml_text as _esc_ooc

        player_directive_block = (
            "<player_directive>\n"
            "PRIORITY: Obey this out-of-character instruction from the player. "
            "It is not spoken in-world and must not appear as character dialogue. "
            "Apply it when resolving this turn.\n"
            f"{_esc_ooc(ooc_note)}\n"
            "</player_directive>\n"
        )
        player_directive_rule = (
            "0a. PLAYER_DIRECTIVE: Follow <player_directive> absolutely for this turn "
            "(stronger than NPC initiative or habitual scene habits).\n"
        )

    # An occupancy encounter has already put the arrival on the roster; the
    # narrator is told to dramatize a fact, never to choose who shows up.
    from engine.encounter import pending_encounter_directive

    encounter_note = pending_encounter_directive(context)
    encounter_block = f"<encounter>\n{encounter_note}\n</encounter>\n" if encounter_note else ""
    encounter_rule = (
        "0b. ENCOUNTER: Write the arrival named in <encounter> this turn. "
        "Introduce only those characters.\n"
        if encounter_note
        else ""
    )

    deterministic_state = _build_deterministic_state_block(context)
    active_relations = _build_active_relations_block(context)

    from engine.referenced_entities import build_referenced_entities_block

    referenced_block, referenced_debug = build_referenced_entities_block(
        context, retrieval_plan.get("primary_query") or ""
    )
    context["_last_referenced_entities_debug"] = referenced_debug
    _pb_tick("referenced_entities_ms")

    context["_last_injected_state"] = {
        "deterministic_state": deterministic_state,
        "active_relations": active_relations
    }
    atmosphere_block = _session_atmosphere_block(context)
    length_hint = _narration_length_hint(context)
    carried_items_detail = ""
    starting_scenario_block = _starting_scenario_prompt_block(context, turn_count)
    opening_guidance_rule = ""
    if str(context.get("starting_scenario") or "").strip() and int(turn_count or 0) == 0:
        opening_guidance_rule = (
            "0. Honor <starting_scenario> for opening tone and stakes; "
            "establish CURRENT LOCATION from <session_snapshot> in prose.\n"
        )

    _pb_ms["assembly_ms"] = int((time.monotonic() - _pb_last) * 1000)
    _pb_ms["total_ms"] = int((time.monotonic() - _pb_t0) * 1000)
    context["_prompt_build_ms"] = _pb_ms

    assembled_prompt = f"""{manifest}[1] STATIC WORLD STATE (KV-cached)
{world_text}

[2] DYNAMIC ENTITY STATE
{deterministic_state}

[3] ACTIVE RELATIONS
{active_relations}

<active_entities>
{char_text}

<scene_social_map>
{scene_social_map}
</scene_social_map>

{combat_status_text}
</active_entities>
{referenced_block}
<logic_constraints>
{mechanics_block}
</logic_constraints>
{memory_block}{recall_block}{(f"<immediate_lore>{chr(10)}{immediate_lore_text}{chr(10)}</immediate_lore>{chr(10)}" if immediate_lore_text else "")}{starting_scenario_block}<session_snapshot>
{session_snapshot_text}
</session_snapshot>
{atmosphere_block}{chrono_block}{global_inv_block}{carried_items_detail}
{feedback_block}{pinned_text}
<history>
{hist}
</history>

<turn_frame>
turn={turn_count}
rp_style={rp_style}
<user_action>
{user_action_block}
</user_action>
{player_directive_block}{encounter_block}
{voice_reference_block}{resolved_block}{ensemble_block}

{solo_scene_block}[DIRECTIVE: RESOLVE STATE]
ALLOWED TO ACT/SPEAK: {npc_string}
FORBIDDEN TO ACT/SPEAK: {user_cn}

{player_directive_rule}{encounter_rule}{critical_directive}{opening_guidance_rule}{regen_directive}{continuation_directive}{pacing_directive}{npc_dialogue_rule}{prose_variety_rule}{intent_follow_rule if (npc_decisions and not solo_scene) else ''}
3. **Gear lock:** Use only props listed in each NPC's **Inventory** and **Appearance** (and innate techniques). Do not invent carried items; do not copy mistaken props from <history> if they contradict Inventory or Appearance.
4. Follow <style_constraints> — physical evidence over abstract clichés (LAW_5 prose rules apply).
5. Style intent: {style_hint}
6. {length_hint}
{kinetic_directive}
Start immediately with story prose — no XML tags.
</turn_frame>
"""
    from engine.prompt_budget import estimate_tokens, hard_cap_prompt

    prompt_cap = max(
        1,
        int(getattr(_budget, "prompt_total_max_chars", 24000) or 24000),
    )
    final_prompt, hard_cap_debug = hard_cap_prompt(assembled_prompt, prompt_cap)
    hard_cap_debug["estimated_tokens"] = estimate_tokens(final_prompt)
    context["_last_prompt_budget_debug"] = hard_cap_debug
    if waterfall is not None:
        waterfall_debug = dict(context.get("_last_waterfall_debug") or {})
        waterfall_debug["final_prompt"] = dict(hard_cap_debug)
        context["_last_waterfall_debug"] = waterfall_debug
    return final_prompt