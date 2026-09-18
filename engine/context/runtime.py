import json
import re
import time
import uuid
from pathlib import Path
from typing import List, Optional
import yaml

# Lazy import to avoid circular dep at module load time.
def _load_budget():
    try:
        from engine.model_config import load_budget_config
        return load_budget_config()
    except Exception:
        return None

from engine.session_store import (
    recent_bad_feedback_notes,
    recent_good_feedback_excerpts,
    search_session_turns,
)
from engine.memory_store import (
    get_entity_id_by_name, get_entity_ids_by_names, get_active_attributes,
    get_active_attributes_bulk, get_world_time, get_active_relations, get_entity_voice,
    resolve_entity_attributes_for_context,
    get_location_parent_map,
    world_id_from_context,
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
from engine.message_format import (
    compose_prose_markers_prompt_block,
    format_episodic_turn_content,
    format_user_action_for_prompt,
    load_prose_markers,
    neutralize_prompt_markup,
    prose_markers_fingerprint,
)
from engine.context.session_persist import (
    SAVES_DIR,
    delete_session,
    export_session,
    import_session,
    list_sessions,
    load_session,
    patch_session_metadata,
    record_narration_feedback,
    save_session,
)
from engine.context.prompt_blocks import (
    _build_active_relations_block,
    _build_combat_status_block,
    _build_deterministic_state_block,
    _build_scene_social_map,
    _char_to_narrator_block,
    advance_chrono,
    chrono_prompt_block as _chrono_prompt_block,
    format_clock as _format_clock,
    global_inventory_prompt_block as _global_inventory_prompt_block,
    narration_length_hint as _narration_length_hint,
    session_atmosphere_block as _session_atmosphere_block,
    should_surface_time,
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

    te["rag_min_score"] = float(budget.rag_min_score or 0)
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


def _output_contract_narration(markers=None) -> str:
    from engine.user_input_segments import normalize_prose_markers, wrap_pair

    table = normalize_prose_markers(markers)
    d_open, d_close = wrap_pair(table.get("dialogue") or "")
    t_open, t_close = wrap_pair(table.get("thought") or "")
    a_open, a_close = wrap_pair(table.get("action") or "")
    if d_open:
        speak = f"Wrap spoken dialogue as {d_open}...{d_close}."
    else:
        speak = "Spoken dialogue is unmarked in the dialogue field."
    thought = (
        f"Internal thought uses {t_open}...{t_close}."
        if t_open
        else "Internal thought is unmarked when it appears in narration."
    )
    action = (
        f"Physical action uses {a_open}...{a_close}."
        if a_open
        else "Physical action is unmarked prose."
    )
    return f"""<output_contract>
Write natural, flowing prose. Mix dialogue, action, and thought organically to create a cinematic flow.
{speak} {thought} {action}
Inside the prose itself: no labels, no headers, no markup, no meta commentary. Just the story.
Props match <active_entities> Inventory and Appearance — <history> does not override them.
</output_contract>"""


def _narrator_brief_from_context(context: Optional[dict] = None) -> str:
    """Session world narrator orders (`system_directive` + legacy `narrator_style`)."""
    ctx = context or {}
    cached = str(ctx.get("narrator_brief") or "").strip()
    if cached:
        return cached
    sm = ctx.get("state_manager")
    config = getattr(sm, "config", None) if sm is not None else None
    if isinstance(config, dict):
        return compose_narrator_brief(config)
    return ""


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


def _compile_system_prompt(
    tier: str,
    user_char: str,
    protocol_key: str,
    *,
    world_brief: str = "",
    markers=None,
    compact: bool = False,
) -> str:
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
    parts = [kernel]
    brief = str(world_brief or "").strip()
    if brief:
        # After engine laws so hard rules stay authoritative; before protocol/style
        # so world voice steers tone for the active scene state.
        parts.append(f"<world_narrator_orders>\n{brief}\n</world_narrator_orders>")
    parts.append(compose_prose_markers_prompt_block(markers))
    if not compact:
        pov_block = (lib.get("pov_alignment") or {}).get("content", "").strip()
        if pov_block:
            parts.append(pov_block)
    parts.append(protocol)
    if not compact:
        parts.append(style)
        # Style demo must match the active protocol - a kinetic example on a social
        # turn both wastes budget and pulls the narrator toward action prose.
        example_key = "example_social" if protocol_key == "social" else "example"
        example_block = (lib.get(example_key) or {}).get("content", "").strip()
        if example_block:
            parts.append(example_block)
    parts.append(_output_contract_narration(markers))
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


# Session-stable system prompt cache.
# Key: (tier, user_char_lower, compact_flag). All inputs are deterministic
# within a session; the cache avoids re-rendering the large YAML-compiled
# prompt strings on every turn.
_SYSTEM_PROMPT_CACHE: dict[tuple, str] = {}


def compile_system_prompt(
    tier: str,
    user_char: str,
    context: Optional[dict] = None,
    economy: Optional[dict] = None,
) -> str:
    economy = economy or {}
    protocol_key = _protocol_key_for_turn(tier, context)
    world_brief = _narrator_brief_from_context(context)
    markers = load_prose_markers()
    cache_key = (
        tier,
        (user_char or "").strip().lower(),
        protocol_key,
        bool(economy.get("compact_narration_system")),
        world_brief,
        prose_markers_fingerprint(markers),
        7,  # bump when narration output contract / library.yaml revision changes
    )
    cached = _SYSTEM_PROMPT_CACHE.get(cache_key)
    if cached is not None:
        return cached
    compact = bool(economy.get("compact_narration_system"))
    result = _compile_system_prompt(
        tier,
        user_char,
        protocol_key,
        world_brief=world_brief,
        markers=markers,
        compact=compact,
    )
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


_MARKUP_TAG_RE = re.compile(r"<(/?)([A-Za-z_][\w.\-]*)[^>]*?>")
_TRUNCATION_MARKER = "\n[… truncated …]"


def _unclosed_tags(text: str) -> List[str]:
    """Tag names left open by ``text``, outermost first."""
    stack: List[str] = []
    for match in _MARKUP_TAG_RE.finditer(text):
        if match.group(0).endswith("/>"):
            continue
        closing, name = match.group(1), match.group(2)
        if not closing:
            stack.append(name)
        elif name in stack:
            while stack and stack.pop() != name:
                pass
    return stack


def _clamp_plain_text(text: str, max_chars: Optional[int]) -> str:
    """Truncate to a char budget without leaving malformed markup behind.

    Prompt blocks are tag-wrapped, so a raw slice can end inside ``<memory_cont`` or drop
    the closing tag entirely — and the model imitates whatever shape it is shown. Cuts on
    a line boundary when one is near, discards a half-written tag, then re-closes whatever
    the kept text left open.
    """
    if max_chars is None or text is None or max_chars <= 0:
        return text or ""
    if len(text) <= max_chars:
        return text
    if max_chars <= len(_TRUNCATION_MARKER):
        return ""

    budget = max_chars - len(_TRUNCATION_MARKER)
    for _ in range(6):
        if budget <= 0:
            break
        head = text[:budget]
        last_open = head.rfind("<")
        if last_open > head.rfind(">"):
            head = head[:last_open]
        newline = head.rfind("\n")
        if newline > 0 and newline >= len(head) // 2:
            head = head[:newline]
        head = head.rstrip()
        closers = "".join(f"</{name}>" for name in reversed(_unclosed_tags(head)))
        out = head + _TRUNCATION_MARKER + (f"\n{closers}" if closers else "")
        if len(out) <= max_chars:
            return out
        budget -= max(1, len(out) - max_chars)
    return ""


def enqueue_event_embedding(context, event_id, content) -> None:
    """Background-embed a canonical event when the session has a live embedder."""
    if not event_id or not context or not context.get("memory_embeddings_enabled"):
        return
    text = str(content or "").strip()
    if not text:
        return
    import threading
    from engine.memory_retrieval import _embed_and_store_event

    sm_cfg = getattr(context.get("state_manager"), "config", None)
    threading.Thread(
        target=_embed_and_store_event,
        args=(event_id, text, sm_cfg),
        daemon=True,
    ).start()


def get_decision_system_prompt() -> str:
    """Load NPC decision system prompt from engine/prompts/library.yaml."""
    lib = _load_prompt_library()
    decision_block = lib.get("decision") or {}
    if isinstance(decision_block, dict):
        return str(decision_block.get("content") or "").strip()
    return str(decision_block).strip()


def get_prompt_library_section(name: str, *, default: str = "") -> str:
    """Load a named ``content`` block from engine/prompts/library.yaml."""
    lib = _load_prompt_library()
    block = lib.get(name) or {}
    if isinstance(block, dict):
        text = str(block.get("content") or "").strip()
    else:
        text = str(block or "").strip()
    return text or default


def get_analyst_extractor_system_prompt() -> str:
    return get_prompt_library_section(
        "analyst_extractor",
        default=(
            "You are a state extraction analyst. Return ONLY a valid JSON object "
            "matching the requested schema.\n"
            "CRITICAL: Never output literal placeholder text like 'TargetNPC' or 'Player'. "
            "You MUST resolve entity names to the actual character names present in the "
            "scene roster and message."
        ),
    )


def get_analyst_validator_system_prompt() -> str:
    return get_prompt_library_section(
        "analyst_validator",
        default="You are a transition logic validator. Return ONLY valid JSON.",
    )


def _starting_scenario_prompt_block(context: dict, turn_count: int = 0) -> str:
    """Opening guidance (tone/stakes/approach) — not the physical location. Turn 0 only."""
    if int(turn_count or 0) > 0:
        return ""
    text = str(context.get("starting_scenario") or "").strip()
    if not text:
        return ""
    return (
        "<starting_scenario>\n"
        "This opening was already shown to the player as the session start. "
        "Continue from that situation; do not reprint or re-stage it.\n"
        "Honor CURRENT LOCATION in <session_snapshot>; do not relocate the scene unless the player moves.\n"
        f"{text}\n"
        "</starting_scenario>\n\n"
    )


def compose_narrator_brief(config: Optional[dict] = None) -> str:
    """Join `system_directive` and legacy `narrator_style` into one standing prompt."""
    cfg = config or {}
    parts = []
    seen = set()
    for key in ("system_directive", "narrator_style"):
        text = str(cfg.get(key) or "").strip()
        if not text or text in seen:
            continue
        seen.add(text)
        parts.append(text)
    return "\n\n".join(parts)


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
    # Live turns rebuild context["system"] via compile_system_prompt (YAML library
    # + this world narrator brief). Persist the brief so it is not lost.
    config = state_manager.config
    brief = compose_narrator_brief(config)
    system = brief or "You are a roleplay engine."

    token_economy = resolve_token_economy(config, token_economy_preset)
    max_hist = token_economy.get("max_history_turns")
    _hist_turns = int(max_hist) if max_hist is not None else 5
    max_his_size = max(2, _hist_turns * 2)
    
    runtime_cfg = (config.get("system_runtime") or {})
    chrono_cfg = runtime_cfg.get("chrono_tracker") or {}
    start_minutes = int(chrono_cfg.get("start_minutes", 9 * 60))
    day_start = int(chrono_cfg.get("start_day", 1))
    start_weekday = int(chrono_cfg.get("start_weekday", 0)) % 7
    try:
        authored_pace = int(chrono_cfg.get("minutes_per_turn", 0) or 0)
    except (TypeError, ValueError):
        authored_pace = 0
    if authored_pace == 5:
        authored_pace = 0

    if use_inventory is None:
        use_inventory = rp_style not in {"romance", "slice", "slice_of_life"}

    global_inv_seed = runtime_cfg.get("global_inventory") or []
    if not isinstance(global_inv_seed, list):
        global_inv_seed = []

    ctx = {
        "state_manager": state_manager,
        "system": system,
        "narrator_brief": brief,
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
            "minutes_per_turn": authored_pace,
            "tick_opt_in": authored_pace > 0,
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
        "prose_format": "asterisk",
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
    Writes this context's ``memory_session_id`` only. Skips empty narration
    and duplicate graph-only rows.
    """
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
    if not isinstance(witnesses, list) or not witnesses:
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
        enqueue_event_embedding(context, event_id, content)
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


def normalize_intent_plan(parsed: dict) -> dict:
    """
    Intent is a planner only: action + beat + target. Drop legacy dialogue keys.
    """
    if not isinstance(parsed, dict):
        return parsed
    rows = parsed.get("actions")
    if isinstance(rows, list):
        decisions = rows
    else:
        decisions = [
            dec for name, dec in parsed.items()
            if name != "environment_event" and isinstance(dec, dict)
        ]
    for dec in decisions:
        if not isinstance(dec, dict):
            continue
        dec.pop("dialogue", None)
        speech = dec.pop("speech", None)
        line = dec.pop("line", None)
        legacy = str(speech or line or "").strip()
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
    rows = parsed.get("actions")
    if isinstance(rows, list):
        decisions = [
            (str(dec.get("actor_name") or dec.get("actor_id") or "").strip(), dec)
            for dec in rows
            if isinstance(dec, dict)
        ]
    else:
        decisions = [
            (str(name), dec)
            for name, dec in parsed.items()
            if name != "environment_event" and isinstance(dec, dict)
        ]
    for name, dec in decisions:
        if not name:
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
        # Technique was refused — reinforce abort without naming the blocked move.
        if str(dec.get("blocked_technique") or "").strip():
            from engine.technique_mechanics import NPC_TECHNIQUE_ABORT_NARRATOR_NOTE

            parts.append(NPC_TECHNIQUE_ABORT_NARRATOR_NOTE)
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
        lines.append(
            f"- Turn {row.get('turn_number', 0)}: {neutralize_prompt_markup(content)}"
        )
    if not lines:
        return ""
    return "**Witnessed memory:**\n" + "\n".join(lines)


def build_decision_prompt(context, user_input):
    from engine.combat_state import format_vitals_line, is_defeated
    scene_npcs = _scene_npcs(context)
    scene_npcs.sort(key=lambda x: str(x.get("name") or "").lower())
    acting = [c for c in scene_npcs if not is_defeated(c)]

    if not scene_npcs:
        return ""

    social_map = _build_scene_social_map(context)
    user_cn = user_character_label_for_prompt(context)

    npc_blocks = []
    for npc in scene_npcs:
        npc_name = str(npc.get("name") or "")
        if is_defeated(npc):
            lines = [f"## {npc_name}"]
            lines.append(
                "**Status:** DEFEATED / incapacitated. Present in the scene; cannot act or speak."
            )
            vitals = format_vitals_line(npc, context)
            if vitals:
                lines.append(vitals)
            npc_blocks.append("\n".join(lines))
            continue
        lines = [f"## {npc_name}"]
        goals = ", ".join(npc.get("goals", []))
        if goals:
            lines.append(f"**Goals:** {_clamp_plain_text(goals, 280)}")
        enemies = ", ".join(npc.get("enemies", []))
        if enemies:
            lines.append(f"**Enemies:** {_clamp_plain_text(enemies, 200)}")
        from engine.authoring import expand_dialogue_placeholders as _expand_dp

        world_nm = getattr(context.get("state_manager"), "world_name", "") or ""
        psychology = _expand_dp(
            (npc.get("psychology_and_rp") or npc.get("personality") or "").strip(),
            user=user_cn,
            character_name=npc_name,
            world=world_nm,
        )
        if psychology:
            lines.append(f"**Psychology:** {_clamp_plain_text(psychology, 420)}")
        combat_b = _expand_dp(
            (npc.get("combat_behavior") or "").strip(),
            user=user_cn,
            character_name=npc_name,
            world=world_nm,
        )
        if combat_b:
            lines.append(f"**Combat Behavior:** {_clamp_plain_text(combat_b, 280)}")
        from engine.catalog_patches import format_technique_id_list

        sm = context.get("state_manager")
        catalog = getattr(sm, "techniques_catalog", None) if sm is not None else None
        if not isinstance(catalog, dict):
            catalog = None
        tech_ids = list(npc.get("base_techniques") or []) + list(
            (npc.get("state") or {}).get("unlocked_techniques") or []
        )
        techs = format_technique_id_list(tech_ids, catalog=catalog)
        if techs and techs != "none":
            lines.append(f"**Available Techniques:** {_clamp_plain_text(techs, 320)}")
        from engine.authoring import character_voice_cues_for_intent

        voice_cues = character_voice_cues_for_intent(
            npc,
            user=user_cn,
            world=world_nm,
        )
        if voice_cues:
            # One short planning line only — full examples stay on the narrator path.
            lines.append(f"**Voice cues (planning):** {_clamp_plain_text(voice_cues, 180)}")
        npc_blocks.append("\n".join(lines))

    npc_text = "\n\n".join(npc_blocks)
    from engine.intent_plan import acting_npc_specs, intent_json_template_v2

    actors = acting_npc_specs(context)
    actor_lines = "\n".join(
        f"- {actor['actor_id']}: {actor['name']}"
        for actor in actors
    ) or "- None"

    combat_status_text = _build_combat_status_block(context, context["characters"])

    json_template = intent_json_template_v2(actors)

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

    # Planner IO contract: action/beat/target only. No message_format essay (narrator-owned).
    prompt = f"""<scene>
{context["scene"]}
</scene>

{history_block}<user_action>
{format_user_action_for_prompt(user_cn, user_input)}
</user_action>

{player_directive_block}<social_map>
{social_map}
</social_map>

<npcs>
{npc_text}
</npcs>

<acting_npcs>
{actor_lines}
</acting_npcs>

{combat_status_text}

[PLANNER CHECKLIST]
- Enemies / <social_map>: marked enemies stay hostile; do not befriend {user_cn} without support; do not attack allies unless betrayal is authored.
- Combat: damaged/energy-spent cast = tactical; Incapacitated = defeated (stop attacking them).
- Progression / anti-loop: advance the beat; do not repeat approach/closing-in or the same action from <recent_history>.
- Every `actor_id` must be copied exactly from <acting_npcs>. At most one action per actor.
- BEAT: one plain note (tone/subtext/stakes) for the narrator. No quoted lines. No dialogue/speech/line fields.
- Obey <player_directive> when present. Output ONLY the JSON object below:
  {json_template}
"""
    # Cap so large casts cannot explode psychology/secrets into the planner.
    max_decision_chars = 5600
    if len(prompt) > max_decision_chars:
        prompt = (
            prompt[: max_decision_chars - 40].rstrip()
            + "\n[… decision prompt truncated …]\n"
        )
    return prompt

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


def _scene_npcs(context: dict) -> list:
    """Non-player roster currently in the scene, including defeated/incapacitated."""
    out = []
    for c in (context.get("characters") or []):
        if not isinstance(c, dict):
            continue
        if is_session_player(c, context):
            continue
        out.append(c)
    return out


def _defeated_npcs(context: dict) -> list:
    from engine.combat_state import is_defeated

    return [c for c in _scene_npcs(context) if is_defeated(c)]


def _eligible_npcs(context: dict) -> list:
    from engine.combat_state import is_defeated

    return [c for c in _scene_npcs(context) if not is_defeated(c)]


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
    user_text = str(user_input or "").strip()
    npc_text = str(npc_decisions or "").strip()
    roster_names = " ".join(
        str(c.get("name") or "").strip() for c in (active_sorted or []) if isinstance(c, dict) and c.get("name")
    )
    intent_extras: list[str] = []
    if parsed_intent:
        from engine.nce.intent_prefetch import extract_intent_retrieval_tokens

        intent_extras = extract_intent_retrieval_tokens(parsed_intent)
    primary_query = " ".join(part for part in [user_text, npc_text, *intent_extras] if part).strip()
    recall_query = primary_query
    memory_query = primary_query
    nce_extras = [t for t in [user_text, npc_text, roster_names, *intent_extras] if t]
    return {
        "primary_query": primary_query,
        "recall_query": recall_query or primary_query,
        "memory_query": memory_query or primary_query,
        "nce_extras": nce_extras,
        "intent_extras": intent_extras,
    }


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
    name_to_eid = (
        get_entity_ids_by_names(char_names, world_id=world_id_from_context(context))
        if char_names
        else {}
    )
    eid_list = list(name_to_eid.values())
    char_attrs_by_eid = resolve_entity_attributes_for_context(eid_list, context) if eid_list else {}
    char_locations = collect_scene_character_locations(active_sorted, name_to_eid, char_attrs_by_eid)
    try:
        parent_map = get_location_parent_map(world_id=world_id_from_context(context))
    except ValueError:
        parent_map = {}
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
            techniques=getattr(state, "techniques_catalog", None) or getattr(state, "techniques", None) or {},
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

    # A branch owns only its post-fork events; without lineage it would read as a
    # session with no past. Unforked sessions skip the lineage query entirely.
    _mem_scope: list = []
    if _mem_session and int(context.get("fork_turn_number") or 0) > 0:
        from engine.memory_replay import episodic_lineage_scope

        _mem_scope = episodic_lineage_scope(_mem_session, context)

    _mem_hits: list = []
    _mem_broaden_dbg: dict = {}
    _injectable: dict = {}
    _mem_lane_dbg: dict = {}
    if _mem_session:
        from engine.memory_retrieval import (
            broaden_memory_query,
            filter_episodic_hits_for_prompt,
            retrieve_memory_context,
        )
        from engine.memory_store import resolve_memory_event_id

        _mem_sid_int = resolve_memory_event_id(context)
        _active_names = [c.get("name") for c in active_sorted if c.get("name")] or None
        _scene_names = [
            str(c.get("name") or "").strip()
            for c in (context.get("characters") or [])
            if isinstance(c, dict) and str(c.get("name") or "").strip()
        ]
        _mem_query = retrieval_plan["memory_query"]
        _mem_cfg = dict(getattr(state, "config", None) or {})
        _te_mode = te.get("memory_retrieval_mode")
        if _te_mode:
            _mem_cfg["memory_retrieval_mode"] = _te_mode
        try:
            _mem_turn = int(turn_count) if turn_count is not None else None
        except (TypeError, ValueError):
            _mem_turn = None

        _mem_hits = retrieve_memory_context(
            query=_mem_query,
            session_id=_mem_sid_int,
            active_entity_names=_active_names,
            limit_per_source=_mem_k_i,
            total_limit=max(_mem_k_i, 5),
            include_graph=False,
            config=_mem_cfg,
            current_turn=_mem_turn,
            out_debug=_mem_lane_dbg,
            scene_names=_scene_names,
            session_scope=_mem_scope or None,
        )
        _mem_lane_dbg["lineage_segments"] = len(_mem_scope)

        _injectable = filter_episodic_hits_for_prompt(_mem_hits)
        if te.get("memory_broaden_once") and not _injectable:
            _broad_q = broaden_memory_query(retrieval_plan)
            if _broad_q and _broad_q != str(_mem_query or "").strip():
                _hit_count_before = len(_mem_hits)
                _second_dbg: dict = {}
                _second = retrieve_memory_context(
                    query=_broad_q,
                    session_id=_mem_sid_int,
                    active_entity_names=_active_names,
                    limit_per_source=_mem_k_i,
                    total_limit=max(_mem_k_i, 5),
                    include_graph=False,
                    config=_mem_cfg,
                    current_turn=_mem_turn,
                    out_debug=_second_dbg,
                    scene_names=_scene_names,
                    session_scope=_mem_scope or None,
                )
                _second_dbg["lineage_segments"] = len(_mem_scope)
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
                    _mem_lane_dbg = _second_dbg

    if _injectable:
        _epi_lines = [
            f"- Turn {turn_no}: {neutralize_prompt_markup(_injectable[turn_no]['content'][:220])}"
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
        "mode": _mem_lane_dbg.get("mode") or "rrf",
        "session_id": _mem_session,
        "query_preview": str(
            (_mem_broaden_dbg.get("query_preview_after") if _mem_broaden_dbg.get("broadened") else None)
            or retrieval_plan.get("memory_query")
            or ""
        )[:160],
        "hit_count": len(_mem_hits),
        "bm25_candidates": int(_mem_lane_dbg.get("bm25_candidates") or 0),
        "semantic_candidates": int(_mem_lane_dbg.get("semantic_candidates") or 0),
        "fused_count": int(_mem_lane_dbg.get("fused_count") or 0),
        "bm25_hits": len(_mem_hits),
        "hits": [
            {
                "id": r.get("id"),
                "turn_number": r.get("turn_number"),
                "type": r.get("type"),
                "source": r.get("source"),
                "fusion_score": r.get("fusion_score"),
                "bm25_rank": r.get("bm25_rank"),
                "semantic_rank": r.get("semantic_rank"),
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
        current_turn = int(context.get("turn_count") or 0)
        hist_n = min(len(context.get("history") or []), max(1, int(context.get("max_his_size") or 5)))
        if current_turn > 0 and hist_n:
            cutoff = max(0, current_turn - hist_n)
            recall_hits = [
                row for row in recall_hits
                if int(row.get("turn_no") or 0) <= cutoff
            ]
        user_needle = re.sub(r"\s+", " ", str(user_input or "")).strip().lower()
        filtered_hits = []
        for row in recall_hits:
            snippet = str(row.get("snippet") or "").replace("\n", " ").strip()
            if not snippet:
                continue
            hay = re.sub(r"[\[\]]", "", snippet).lower()
            if user_needle and len(user_needle) >= 12 and user_needle[:80] in hay:
                continue
            filtered_hits.append(row)
        recall_hits = filtered_hits

        # session_turns carries no witness data, so recall would otherwise be a
        # side channel around the scene-public rule Lane B enforces.
        _recall_before_witness = len(recall_hits)
        if recall_hits:
            from engine.memory_retrieval import scene_public_turn_numbers

            _allowed_turns = scene_public_turn_numbers(
                [row.get("turn_no") for row in recall_hits],
                session_id=_mem_sid_int,
                session_scope=_mem_scope or None,
                scene_names=_scene_names,
            )
            recall_hits = [
                row for row in recall_hits if int(row.get("turn_no") or 0) in _allowed_turns
            ]

        context["_last_recall_debug"] = {
            "session_id": _mem_session,
            "query_preview": str(retrieval_plan.get("recall_query") or "")[:160],
            "hit_count": len(recall_hits),
            "hits": len(recall_hits),
            "witness_dropped": _recall_before_witness - len(recall_hits),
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
                    recall_lines.append(
                        f"- Turn {turn_no}: {neutralize_prompt_markup(snippet[:260])}"
                    )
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

        if retrieved_tech:
            seen_titles = set()
            tech_lines = []
            for d in retrieved_tech:
                t = d.get("title")
                if not t or t in seen_titles:
                    continue
                seen_titles.add(t)
                body = d.get("text") or state.techniques.get(t, "") or ""
                body = _clamp_plain_text(body, tech_cap_i)
                if not body:
                    continue
                if str(body).lstrip().startswith("**"):
                    tech_lines.append(body)
                else:
                    display = d.get("name") or t
                    tech_lines.append(f"**{display}**: {body}")
            mechanics_block = "\n".join(tech_lines) if tech_lines else "No additional technique constraints loaded."
        else:
            mechanics_block = "No additional technique constraints loaded."
        world_text = (
            _baseline_world_rules_text(state) if state.world_rules else "No world-rule context loaded."
        )
        context["_last_retrieval_debug"] = {
            **retrieval_debug,
            "path": "technique_retrieval",
            "fallback_used": bool(retrieval_debug.get("permission_fallback_inject")),
            "world_rules": "authored_baseline",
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

    context["_last_dialogue_bank_debug"] = dialogue_debug

    eligible = _eligible_npcs(context)
    defeated = _defeated_npcs(context)
    present = _scene_npcs(context)
    npc_names = [c["name"] for c in eligible if c.get("name")]
    npc_names.sort(key=str.lower)
    defeated_names = [c["name"] for c in defeated if c.get("name")]
    defeated_names.sort(key=str.lower)
    present_names = [c["name"] for c in present if c.get("name")]
    present_names.sort(key=str.lower)
    npc_string = ", ".join(npc_names) if npc_names else "None"
    present_string = ", ".join(present_names) if present_names else "None"
    defeated_note = (
        f" Defeated/incapacitated (present, cannot act or speak): {', '.join(defeated_names)}."
        if defeated_names
        else ""
    )
    solo_scene = not present
    all_npc_down = bool(defeated) and not eligible
    dpr_mode = str(context.get("_dpr_mode") or "").strip().lower()
    social_idle = dpr_mode != "combat" and not (npc_decisions or "").strip()
    if social_idle and present_names:
        act_speak_line = (
            f"SCENE ROSTER (not a speaking checklist): {present_string}.{defeated_note} "
            "Focus on 1–2 characters engaged by <user_action>; others may stay idle/unmentioned (LAW_7)."
        )
        decision_rule = (
            "1d. DECISION: If <user_action> asks go/stay/yes-no or presses to move on, "
            "NPCs choose this tick and narration starts the consequence — no clock/Scott deferral.\n"
        )
    else:
        act_speak_line = f"ALLOWED TO ACT/SPEAK: {npc_string}"
        if defeated_names:
            act_speak_line += (
                f". PRESENT BUT DEFEATED (cannot act or speak): {', '.join(defeated_names)}"
            )
        decision_rule = ""
    critical_directive = (
        "CRITICAL: Every NPC is DEFEATED this turn. Write NO NPC dialogue and NO voluntary NPC actions - only injury, silence, environment, or the player's consequences.\n"
        if all_npc_down
        else ""
    )
    intent_follow_rule = (
        "2. Execute <resolved_npc_actions>: DO / BEAT / AT. "
        "Write spoken lines yourself from <voice_reference> (BEAT is intent, not quotes). "
        "If DO is an aborted mid-motion reset (or NOTE technique gate is present), "
        "narrate only a physical stumble, mistimed swing, or empty miss — "
        "no named techniques, no 'not in repertoire / undefined move' meta, "
        "no catalog ids, and do not invent what technique they meant to use."
    )
    npc_dialogue_rule = (
        "1. SOLO SCENE: no quoted dialogue; third-person only. Do not invent speaking NPCs.\n"
        if solo_scene
        else (
            "1. NPC lines respond to <user_action>, <scene_social_map>, and psychology — enemies stay in character.\n"
            "1b. Match cadence from <voice_reference> when present; write NEW lines (samples are guides, not a teleprompter).\n"
        )
    )

    resolved_block = (
        f"""<resolved_npc_actions>\n{neutralize_prompt_markup(npc_decisions)}\n</resolved_npc_actions>"""
        if npc_decisions
        else ""
    )

    combat_status_text = _build_combat_status_block(context, active_sorted)

    # Set by the referee stage; empty when the world authors no hard rules.
    hard_rules_narrator_block = str(context.get("hard_rules_narrator_block") or "")

    pinned_text = ""
    if context["important"]:
        pinned_text = (
            "\n<pinned_memory>\n"
            + "\n".join(neutralize_prompt_markup(row) for row in context["important"])
            + "\n</pinned_memory>\n"
        )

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
        and c not in defeated
    ]
    voice_reference_block = build_npc_voice_reference_block(
        scene_npcs_for_voice,
        user=user_cn,
        world=world_name,
    )

    # Prefer card voice samples over dialogue-bank ensemble when both would dump.
    ensemble_block = ""
    if exchanges and not (voice_reference_block or "").strip():
        rendered = []
        for ex in exchanges:
            lines = "\n".join(
                [
                    f"{neutralize_prompt_markup(ln.get('speaker'))}: \"{neutralize_prompt_markup(ln.get('text'))}\""
                    for ln in ex.get("lines", [])
                ]
            )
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
            "voice_reference_chars": len(voice_reference_block or ""),
        }

    # Feedback excerpts are stored narration replayed back into the prompt.
    good_lines = [neutralize_prompt_markup(x) for x in recent_good_feedback_excerpts(world_name, limit=3)]
    bad_lines = [neutralize_prompt_markup(x) for x in recent_bad_feedback_notes(world_name, limit=2)]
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
            "or counter-lean beats verbatim from <history>. Match voice from <voice_reference> with fresh stage business. "
            "Focus on 1–2 speakers; idle roster NPCs may stay unmentioned (LAW_7).\n"
        )
    elif str(context.get("_dpr_mode") or "").strip().lower() != "combat":
        prose_variety_rule = (
            "1c. PROGRESSION: Do not repeat physical descriptions, room layouts, weather, clothing, "
            "or clock/floorboard filler from <history>. Advance the beat: answer <user_action>, "
            "change who speaks, or move a decision. Focus on 1–2 speakers; other roster NPCs may "
            "stay idle/unmentioned (LAW_7). Active speakers: at most two sentences each unless interrupted.\n"
        )

    regen_directive = ""
    regen_nonce = context.get("_regen_nonce")
    if regen_nonce is not None and str(regen_nonce).strip():
        avoid = context.get("_regen_avoid_drafts")
        avoid_lines = []
        if isinstance(avoid, list):
            for snippet in avoid[-1:]:
                s = " ".join(str(snippet or "").split()).strip()
                if s:
                    avoid_lines.append(f"  {s}")
        avoid_block = ""
        if avoid_lines:
            avoid_block = (
                "Previous take of THIS SAME turn (do not reuse its blocking, "
                "openings, props, or dialogue wording):\n"
                + "\n".join(avoid_lines)
                + "\n"
            )
        regen_directive = (
            f"0b. REGENERATION nonce={regen_nonce}: Produce a materially different narration — "
            "new physical blocking, different sentence openings, different prop/gesture focus, "
            "and different dialogue wording. Keep scene facts; change the beat and which "
            "characters speak (LAW_7 — do not roll-call every roster NPC).\n"
            f"{avoid_block}"
        )

    from engine.continuation import (
        continuation_directive_block,
        format_continuation_user_action,
        is_continuation_turn,
    )

    continuation_directive = ""
    if is_continuation_turn(context):
        continuation_directive = continuation_directive_block(player_name=user_cn)
    user_action_block = (
        format_continuation_user_action(str(context.get("_continuation_anchor") or ""), player_name=user_cn)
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
            "0. The session already opened with <starting_scenario>; continue from it. "
            "Do not reprint that opening. Establish CURRENT LOCATION from <session_snapshot>.\n"
        )

    _pb_ms["assembly_ms"] = int((time.monotonic() - _pb_last) * 1000)
    _pb_ms["total_ms"] = int((time.monotonic() - _pb_t0) * 1000)
    context["_prompt_build_ms"] = _pb_ms

    from engine.secrets import narrator_secret_lines

    known_secrets_text = narrator_secret_lines(context)
    known_secrets_block = (
        f"<known_secrets>\n{known_secrets_text}\n</known_secrets>\n"
        if known_secrets_text
        else ""
    )

    logic_body = str(mechanics_block or "").strip()
    _logic_filler = {
        "No additional technique constraints loaded.",
        "No additional technique constraints this turn.",
    }
    if logic_body and logic_body not in _logic_filler:
        logic_constraints_block = f"<logic_constraints>\n{mechanics_block}\n</logic_constraints>\n"
    else:
        logic_constraints_block = ""

    assembled_prompt = f"""{manifest}[1] STATIC WORLD STATE (KV-cached)
{world_text}

[2] DYNAMIC ENTITY STATE
{deterministic_state}

[3] ACTIVE RELATIONS
{active_relations}
{known_secrets_block}
<active_entities>
{char_text}

<scene_social_map>
{scene_social_map}
</scene_social_map>

{combat_status_text}
</active_entities>
{referenced_block}
{logic_constraints_block}{memory_block}{recall_block}{(f"<immediate_lore>{chr(10)}{immediate_lore_text}{chr(10)}</immediate_lore>{chr(10)}" if immediate_lore_text else "")}{starting_scenario_block}<session_snapshot>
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
{player_directive_block}{hard_rules_narrator_block}{encounter_block}
{voice_reference_block}{resolved_block}{ensemble_block}

{solo_scene_block}[DIRECTIVE: RESOLVE STATE]
{act_speak_line}
FORBIDDEN TO ACT/SPEAK: {user_cn}

{player_directive_rule}{encounter_rule}{critical_directive}{opening_guidance_rule}{regen_directive}{continuation_directive}{pacing_directive}{npc_dialogue_rule}{decision_rule}{prose_variety_rule}{intent_follow_rule if (npc_decisions and not solo_scene) else ''}
3. Gear lock: Inventory/Appearance props only (no invented carried items; history loses to Inventory).
4. Style: {style_hint}. {length_hint}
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
    # System prompt is uncapped (separate request field); report size for hygiene.
    system_text = str(context.get("system") or "")
    hard_cap_debug["system_chars"] = len(system_text)
    hard_cap_debug["system_estimated_tokens"] = estimate_tokens(system_text) if system_text else 0
    context["_last_prompt_budget_debug"] = hard_cap_debug
    if waterfall is not None:
        waterfall_debug = dict(context.get("_last_waterfall_debug") or {})
        waterfall_debug["final_prompt"] = dict(hard_cap_debug)
        waterfall_debug["voice_reference_chars"] = len(voice_reference_block or "")
        context["_last_waterfall_debug"] = waterfall_debug
    return final_prompt