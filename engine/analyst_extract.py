import json
import logging
import re
from typing import Any, Callable, Dict, List, Optional

from engine.analyst_attributes import (
    MAX_ATTRIBUTE_CHANGES_PER_TURN,
    cap_extractions,
    is_allowed_analyst_attribute,
    is_location_value_sane,
)
from engine.context.runtime import (
    get_analyst_extractor_system_prompt,
    get_prompt_library_section,
)
from engine.analyst_schema import (
    analyst_structured_kwargs,
)
from engine.analyst_types import (
    _clean_json,
    _contains_placeholder_entity,
    _milestone_uses_template_names,
    _normalize_change_item,
    _validate_change_item,
)


def parse_analyst_extraction(
    response: str,
    known_entities: Optional[List[str]] = None,
    db_state: Optional[Dict[str, Any]] = None,
) -> List[Dict[str, Any]]:
    """Parse extractor JSON with alias normalization; keep valid items only.

    `known_entities` are the real names in play this turn; they exempt a name
    from the template-placeholder blocklist.

    A well-formed ``{"changes": []}`` is success (nothing durable changed), not
    a validation failure.
    """
    try:
        raw = json.loads(_clean_json(response))
    except (json.JSONDecodeError, ValueError):
        return []

    changes = raw.get("changes", []) if isinstance(raw, dict) else []
    if not isinstance(changes, list):
        return []

    known = frozenset(
        str(n).strip().lower() for n in (known_entities or []) if str(n or "").strip()
    )

    parsed: List[Dict[str, Any]] = []
    for item in changes:
        norm = _normalize_change_item(item)
        if not norm:
            continue
        if norm.get("type") == "relation" and _contains_placeholder_entity(
            norm.get("subject"), norm.get("object"), known=known
        ):
            continue
        if norm.get("type") == "attribute" and _contains_placeholder_entity(
            norm.get("entity"), known=known
        ):
            continue
        if norm.get("type") == "vitals_delta" and _contains_placeholder_entity(
            norm.get("entity"), known=known
        ):
            continue
        if norm.get("type") in {"spawn_entity", "despawn_entity"} and _contains_placeholder_entity(
            norm.get("entity_id"), known=known
        ):
            continue
        if norm.get("type") == "milestone" and _milestone_uses_template_names(str(norm.get("content") or "")):
            continue
        if norm.get("type") == "complete_agenda" and _contains_placeholder_entity(
            norm.get("entity"), known=known
        ):
            continue
        validated = _validate_change_item(norm)
        if validated is None:
            continue
        row = validated.model_dump()
        if row.get("type") == "attribute":
            attr_key = str(row.get("attribute") or "").strip()
            if not is_allowed_analyst_attribute(attr_key):
                continue
            if attr_key.startswith("location.") and not is_location_value_sane(row.get("new_value")):
                continue
        if row.get("type") == "vitals_delta":
            sev = str(row.get("impact_severity") or "none").strip().lower()
            if sev == "none" and int(row.get("ce_delta") or 0) == 0:
                ca = str(row.get("condition_applied") or "none").strip().lower()
                cr = str(row.get("condition_removed") or "none").strip().lower()
                if ca in ("none", "", "null") and cr in ("none", "", "null"):
                    continue
        parsed.append(row)
    if db_state:
        from engine.analyst_attributes import fill_attribute_baselines

        fill_attribute_baselines(parsed, db_state)
    return cap_extractions(parsed)


def _analyst_raw_claimed_changes(response: str) -> Optional[int]:
    """Return how many change objects the model claimed, or None if unparseable."""
    try:
        raw = json.loads(_clean_json(response))
    except (json.JSONDecodeError, ValueError, TypeError):
        return None
    if not isinstance(raw, dict):
        return None
    changes = raw.get("changes", [])
    if not isinstance(changes, list):
        return None
    return len(changes)


_LEADING_ARTICLE = re.compile(r"^(the|a|an)\s+", re.IGNORECASE)


def _entity_named_in_text(name: str, text_lower: str) -> bool:
    """Whether prose refers to an entity, tolerating articles and modifiers.

    "The Vault" must match "the heavy vault door", so the bare noun is matched
    on word boundaries rather than requiring the full display name verbatim.
    """
    candidate = _LEADING_ARTICLE.sub("", str(name or "").strip()).strip().lower()
    if len(candidate) < 3:
        return False
    return re.search(rf"\b{re.escape(candidate)}\b", text_lower) is not None


def resolve_entity(name: str, char_entities: Dict[int, str]) -> Optional[int]:
    if not name: return None
    name_lower = name.lower()
    for eid, cname in char_entities.items():
        cname_lower = cname.lower()
        if name_lower == cname_lower or name_lower in cname_lower or cname_lower in name_lower:
            return eid
    return None

def is_valid_attribute_key(key: str) -> bool:
    """Validates if a key follows the category.attribute convention."""
    return bool(re.match(r'^[a-zA-Z0-9_]+\.[a-zA-Z0-9_]+$', str(key)))

def get_confidence_tier(confidence: float) -> str:
    """Returns the routing tier for a given confidence score."""
    if confidence >= 0.85:
        return 'auto_commit'
    elif confidence >= 0.60:
        return 'flag'
    else:
        return 'reject'

def calculate_relation_valence(trust_score: float) -> str:
    """Maps a numeric trust score [-1.0, 1.0] to a valence label."""
    if trust_score > 0.5:
        return 'friendly'
    elif trust_score < -0.5:
        return 'hostile'
    else:
        return 'neutral'


def build_extractor_prompt(
    message: str,
    relevant_db_state: str,
    *,
    roster: Optional[List[str]] = None,
    witnesses: Optional[List[str]] = None,
    intent_plan: str = "",
    extraction_mode: str = "combat",
    world_roster: Optional[List[str]] = None,
    scene_objects: Optional[List[str]] = None,
    retry_feedback: str = "",
    active_agendas: Optional[List[Dict[str, str]]] = None,
    user_input: str = "",
    narration: str = "",
    extract_context: Optional[Dict[str, Any]] = None,
) -> tuple[str, str, dict]:
    """Assemble analyst extract system + user prompts (same text sent to the LLM)."""
    system = get_analyst_extractor_system_prompt()
    db_data: Dict[str, Any] = {}
    
    try:
        from engine.analyst_attributes import (
            is_mood_attribute,
            mood_map_prompt_lines,
            normalize_mood_label,
        )

        db_data = json.loads(relevant_db_state)
        schema_info = ""
        for ent, attrs in db_data.items():
            if not isinstance(attrs, dict):
                continue
            mood_parts: List[str] = []
            other_keys: List[str] = []
            for key in sorted(attrs.keys()):
                k = str(key)
                if is_mood_attribute(k):
                    val = attrs.get(key)
                    if val is not None and str(val).strip():
                        _, tier, _ = normalize_mood_label(val)
                        mood_parts.append(f"{k}={val} (tier {tier})")
                else:
                    other_keys.append(k)
            line = f"- {ent}:"
            if mood_parts:
                line += " " + ", ".join(mood_parts)
            if other_keys:
                line += f" keys: {', '.join(other_keys)}"
            elif not mood_parts:
                line += " (no attrs)"
            schema_info += line + "\n"
        schema_info += "\n" + mood_map_prompt_lines() + "\n"
    except (json.JSONDecodeError, KeyError, TypeError, AttributeError):
        schema_info = "No existing schema keys provided."

    roster_line = ""
    if roster:
        roster_line = (
            f"\nSCENE ROSTER (in-scene — attribute, vitals, relation changes): {', '.join(roster)}.\n"
            "Do NOT copy names from this prompt template. Do NOT invent characters not in the message.\n"
        )

    world_line = ""
    if world_roster:
        world_line = (
            f"\nWORLD ROSTER (off-screen characters): {', '.join(world_roster)}.\n"
            "Use despawn_entity when a world-roster character physically leaves the scene "
            "(exits, walks away, dismissed). Arrivals are handled by occupancy — do not spawn.\n"
            "despawn_entity may reference world-roster IDs NOT in the scene roster.\n"
        )

    object_line = ""
    if scene_objects:
        object_line = (
            f"\nSCENE OBJECTS: {', '.join(scene_objects)}. "
            "Extract status.condition when prose alters them (in addition to character changes).\n"
        )

    witness_line = ""
    if witnesses:
        witness_line = (
            f"\n<active_witnesses>{', '.join(witnesses)}</active_witnesses>\n"
            "Attribute/knowledge/vitals/relation subjects must be witnesses. "
            "Do not update off-screen internals.\n"
        )

    agenda_line = ""
    if active_agendas:
        lines = [
            f"- {row.get('entity')}: {row.get('agenda_key')} — {row.get('goal')}"
            for row in active_agendas
            if row.get("entity") and row.get("agenda_key")
        ]
        if lines:
            agenda_line = (
                "\nACTIVE AGENDA KEYS (complete_agenda only when narration clearly finishes the goal; "
                "use roster entity name + key verbatim):\n"
                + "\n".join(lines)
                + "\n"
            )

    intent_block = ""
    if (intent_plan or "").strip():
        intent_block = f"\nIntent plan (validate prose against this):\n{intent_plan.strip()}\n"

    retry_block = ""
    if (retry_feedback or "").strip():
        retry_block = (
            "\nCORRECTIVE RETRY — prior extract rejected. Fix contradicted items; do not repeat bad deltas.\n"
            f"{retry_feedback.strip()}\n"
        )

    mode = str(extraction_mode or "combat").strip().lower()
    social_turn = mode == "social"

    # Compact type list — Python allowlists/normalize are authoritative.
    # Occupancy, clock, combat flag, and /spawn are Python-owned; do not extract them.
    type_lines = [
        'despawn_entity (world-roster character physically leaves the scene; not site travel)',
        'attribute (allowlisted keys only; max '
        f'{MAX_ATTRIBUTE_CHANGES_PER_TURN})',
        'relation (named social edge; prefer over mood-only for trust/betrayal/hatred)',
        'complete_agenda (authored arc finished on-screen; entity + agenda_key from Active Agenda Keys; max 2)',
        'itinerary (set_stops when dialogue commits to a NEW ordered plan; complete_stop when a stop is actually finished on-screen; clear when the plan is cancelled, skipped, or retconned — e.g. decided not to go, changed mind, "didn\'t go"; max 2; labels from prose only)',
        'milestone / lore_invalidate (irreversible story or world retire)',
        'time_skip (only when TIME SKIP CANDIDATE block below applies; omit minutes — Python applies them)',
    ]
    if not social_turn:
        type_lines.insert(
            0,
            'vitals_delta (residual only — when narrator shows injury not already applied by '
            'technique/combat math; max 2; skip threats/misses)',
        )
    elif social_turn:
        type_lines.insert(
            0,
            'vitals_delta (residual contact damage only — rare; technique/ghost commands own HP)',
        )

    attr_keys = (
        "status.mood|emotional_state, status.condition, status.form, location.current, "
        "inventory.<item_id> bool (true gain / false|0 loss), knowledge.<topic>, "
        "technique.<id>.level, technique.<id>.unlock (true grant / false revoke unlocked only)"
    )

    if social_turn:
        mood_rule = get_prompt_library_section(
            "analyst_mood_social",
            default=(
                "MOOD: Emit status.mood / emotional_state ONLY for NPCs on a clear emotional beat. "
                "Never write the player character's mood — they own that in their own lines. "
                "Still extract player inventory, location, vitals, and mechanical conditions."
            ),
        )
        example_changes = """[
    {"type": "attribute", "entity": "NPC", "attribute": "status.mood", "new_value": "irritated", "confidence": 0.85},
    {"type": "relation", "subject": "NPC", "predicate": "hostile_toward", "object": "PC", "strength": 0.55, "valence": "negative", "confidence": 0.8}
  ]"""
        example_note = (
            "Shape example: use only listed mood labels; Python fills baselines from Known Schema. "
            "Quiet/banter → {\"changes\":[]}. Downshift example: angry → irritated or softened when prose cools."
        )
    else:
        mood_rule = get_prompt_library_section(
            "analyst_mood_combat",
            default=(
                "MOOD: NPC status.mood only when prose shows a clear emotional shift — not "
                "routine combat focus or micro-tells. Never write the player character's mood."
            ),
        )
        example_changes = """[
    {"type": "vitals_delta", "entity": "NPC", "impact_severity": "medium", "ce_delta": -15, "condition_applied": "none", "condition_removed": "none", "confidence": 0.9},
    {"type": "attribute", "entity": "NPC", "attribute": "status.mood", "new_value": "angry", "confidence": 0.85}
  ]"""
        example_note = (
            "Shape example: omit mood when tier unchanged; Python applies mood baseline from Known Schema."
        )

    location_rule = (
        "LOCATION CHANGES: Macro-scale only. Extract `location.current` when someone "
        "changes site (building, street, diner, park, venue, club, stage, garage as a "
        "*place* when prose treats it as the scene). "
        "Do not extract a room, door, booth, bathroom, hallway, or kitchen inside the current place — "
        "those stay at the parent site. Do not extract signposts or things passed on the way. "
        "When <canonical_frame> includes Scene lines, that site is prior simulation truth; when this turn's prose "
        "clearly establishes a different site than the frame, emit location.current for affected roster members. "
        "When the frame omits Scene (session location pin), do not emit location.current. "
        "When prose only restates the frame site, omit location.current. "
        "Prefer authored catalog names when they match. Everyday place names (venue, club, diner, Lee's Palace) "
        "are valid even when absent from Known Schema — Python registers them on `session_locations` for this save."
    )

    frame_note = (
        "The Message may include <canonical_frame>, <recent_history>, and <analyst_episodic> before the player line. "
        "Treat the frame as prior HUD truth; extract deltas the narration actually changes."
    )

    turn_blob = f"{user_input or ''}\n{narration or ''}".strip() or str(message or "")
    from engine.analyst_time_skip import build_time_skip_extractor_hint

    time_skip_hint = build_time_skip_extractor_hint(turn_blob, extract_context)

    prompt = f"""Extract durable world-state deltas. Return ONLY {{"changes":[...]}}.
Python allowlists discard invalid keys, item ids, and character names — do not invent those.
Everyday places (diner, street, venue, club, stage) are valid location.current values even when absent from Known Schema; they mint onto session_locations when committed. Rooms, doors, and on-the-way landmarks of the current site are not.

TYPES (lowercase "type" on every change):
- """ + "\n- ".join(type_lines) + f"""

ATTRIBUTE KEYS: {attr_keys}
Reuse Known Schema keys verbatim. Skip micro-narration (posture/eyes/grip). Prefer 0-2 attrs on banter.
{mood_rule}
{location_rule}
Use roster/message names only — never TargetNPC, Player, or template placeholders.
Empty turn -> {{"changes": []}}.
{roster_line}{world_line}{object_line}{witness_line}{agenda_line}
Known Schema:
{schema_info}
{intent_block}{retry_block}{time_skip_hint}
{frame_note}
Message: {message}

{example_note}
{{
  "changes": {example_changes}
}}"""

    from engine.model_context import fit_task_user_prompt, plan_context_pack, task_completion_tokens
    from engine.analyst_schema_context import analyst_extraction_schema_for_turn

    pack = plan_context_pack(task="analyst")
    if pack.window_tokens <= 2048:
        # Keep the JSON contract and the turn message; drop the shape example.
        prompt = prompt.replace(example_changes, "[]")
    prompt, _fit = fit_task_user_prompt(prompt, "analyst", system_text=system)
    return system, prompt, _fit if isinstance(_fit, dict) else {}


def run_extractor(
    message: str,
    relevant_db_state: str,
    ask_fn: Callable,
    *,
    roster: Optional[List[str]] = None,
    witnesses: Optional[List[str]] = None,
    intent_plan: str = "",
    extraction_mode: str = "combat",
    world_roster: Optional[List[str]] = None,
    scene_objects: Optional[List[str]] = None,
    retry_feedback: str = "",
    extract_debug: Optional[Dict[str, Any]] = None,
    active_agendas: Optional[List[Dict[str, str]]] = None,
    schema_context: Optional[Any] = None,
    user_input: str = "",
    narration: str = "",
    extract_context: Optional[Dict[str, Any]] = None,
) -> List[Dict[str, Any]]:
    system, prompt, _fit = build_extractor_prompt(
        message,
        relevant_db_state,
        roster=roster,
        witnesses=witnesses,
        intent_plan=intent_plan,
        extraction_mode=extraction_mode,
        world_roster=world_roster,
        scene_objects=scene_objects,
        retry_feedback=retry_feedback,
        active_agendas=active_agendas,
        user_input=user_input,
        narration=narration,
        extract_context=extract_context,
    )
    mode = str(extraction_mode or "combat").strip().lower()

    from engine.model_context import plan_context_pack, task_completion_tokens
    from engine.analyst_schema_context import analyst_extraction_schema_for_turn

    pack = plan_context_pack(task="analyst")
    extract_schema = analyst_extraction_schema_for_turn(
        extraction_mode=mode,
        schema_context=schema_context,
    )
    db_data: Dict[str, Any] = {}
    try:
        db_data = json.loads(relevant_db_state)
    except (json.JSONDecodeError, TypeError, ValueError):
        db_data = {}
    response, _, _, _ = ask_fn(
        prompt,
        system,
        temperature=0.2,
        max_tokens=task_completion_tokens("analyst", pack.window_tokens),
        **analyst_structured_kwargs(extraction_mode=mode, schema=extract_schema),
    )
    known_entities = [
        *(roster or []),
        *(world_roster or []),
        *(witnesses or []),
        *(scene_objects or []),
    ]
    try:
        known_entities.extend(json.loads(relevant_db_state).keys())
    except (json.JSONDecodeError, ValueError, AttributeError, TypeError):
        pass
    parsed = parse_analyst_extraction(
        response,
        known_entities=known_entities,
        db_state=db_data if isinstance(db_data, dict) else None,
    )
    claimed = _analyst_raw_claimed_changes(response)
    if parsed:
        parse_kind = "ok"
    elif claimed is None:
        parse_kind = "invalid_json"
    elif claimed == 0:
        parse_kind = "empty"
    else:
        parse_kind = "rejected"
    if extract_debug is not None:
        extract_debug["parse"] = parse_kind
        extract_debug["claimed"] = claimed
        extract_debug["analyst_prompt_pack"] = _fit
        extract_debug["schema_mode"] = mode
        extract_debug["schema_dynamic"] = schema_context is not None
    if not parsed:
        if parse_kind == "invalid_json":
            logging.getLogger(__name__).warning(
                "Extraction validation failed: analyst response was not valid JSON"
            )
        elif parse_kind == "rejected":
            logging.getLogger(__name__).warning(
                "Extraction validation failed: %d proposed change(s) rejected after normalization",
                claimed,
            )
        # empty → intentional {"changes": []}; stay quiet
    return parsed
