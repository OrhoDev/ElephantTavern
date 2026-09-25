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
    response: str, known_entities: Optional[List[str]] = None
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
) -> List[Dict[str, Any]]:
    system = get_analyst_extractor_system_prompt()
    
    try:
        db_data = json.loads(relevant_db_state)
        schema_info = ""
        for ent, attrs in db_data.items():
            keys = list(attrs.keys())
            if keys:
                schema_info += f"- {ent} existing keys: {', '.join(keys)}\n"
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
        'milestone / lore_invalidate (irreversible story or world retire)',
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
        "inventory.<item_id> bool, knowledge.<topic>, technique.<id>.level"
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
    {"type": "attribute", "entity": "NPC", "attribute": "status.mood", "old_value": "calm", "new_value": "irritated", "confidence": 0.85},
    {"type": "relation", "subject": "NPC", "predicate": "hostile_toward", "object": "PC", "strength": 0.55, "valence": "negative", "confidence": 0.8}
  ]"""
        example_note = (
            "Shape example is a CLEAR but mild beat (irritation + soft hostility). "
            "Quiet/banter turns should return {\"changes\":[]} instead. "
            "Use furious/devastated only when prose shows open rage, violence, or betrayal."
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
    {"type": "attribute", "entity": "NPC", "attribute": "status.mood", "old_value": "calm", "new_value": "angry", "confidence": 0.85}
  ]"""
        example_note = "Shape example (replace NPC/PC with real roster names):"

    location_rule = (
        "LOCATION CHANGES: Macro-scale only. Extract `location.current` when someone "
        "changes site (a building, street, diner, park, another town). Do not extract "
        "a room, door, booth, bathroom, hallway, or kitchen inside the current place — "
        "those stay at the parent site. Do not extract a signpost, lamppost, or "
        "anything they pass on the way — wait for the destination. Prefer an authored "
        "catalog name when it matches. "
        "Session travel to a new scene is committed in Python before this extract — do not "
        "re-emit location.current for the player or companions when prose only restates the live scene. "
        "Do not invent famous landmarks that contradict the world. Place labels are not catalog ids."
    )

    prompt = f"""Extract durable world-state deltas. Return ONLY {{"changes":[...]}}.
Python allowlists discard invalid keys, item ids, and character names — do not invent those.
Everyday places (diner, street) are valid location.current values even when absent from Known Schema. Rooms, doors, and on-the-way landmarks of the current site are not.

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
{intent_block}{retry_block}
Message: {message}

{example_note}
{{
  "changes": {example_changes}
}}"""

    from engine.model_context import fit_task_user_prompt, plan_context_pack, task_completion_tokens

    pack = plan_context_pack(task="analyst")
    if pack.window_tokens <= 2048:
        # Keep the JSON contract and the turn message; drop the shape example.
        prompt = prompt.replace(example_changes, "[]")
    prompt, _fit = fit_task_user_prompt(prompt, "analyst", system_text=system)

    response, _, _, _ = ask_fn(
        prompt,
        system,
        temperature=0.2,
        max_tokens=task_completion_tokens("analyst", pack.window_tokens),
        **analyst_structured_kwargs(),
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
    parsed = parse_analyst_extraction(response, known_entities=known_entities)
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
