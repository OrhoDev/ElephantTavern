import json
import logging
import os
import re
from typing import Any, Callable, Dict, List, Optional

from engine.analyst.attributes import (
    MAX_ATTRIBUTE_CHANGES_PER_TURN,
    cap_extractions,
    is_allowed_analyst_attribute,
    is_location_value_sane,
)
from engine.context.runtime import (
    get_analyst_extractor_system_prompt,
    get_prompt_library_section,
)
from engine.analyst.schema import (
    analyst_structured_kwargs,
)
from engine.analyst.types import (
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
    *,
    social_mode: bool = False,
    context: Optional[Dict[str, Any]] = None,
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
        if norm.get("type") == "secret_discover" and _contains_placeholder_entity(
            norm.get("entity"), known=known
        ):
            continue
        validated = _validate_change_item(norm)
        if validated is None:
            continue
        row = validated.model_dump()
        if row.get("type") == "attribute":
            attr_key = str(row.get("attribute") or "").strip()
            if attr_key.startswith("location.") and attr_key not in (
                "location.current",
                "location",
            ):
                continue
            if attr_key in ("location.current", "location"):
                loc_val = str(row.get("new_value") or "").strip()
                if not loc_val or not is_location_value_sane(loc_val):
                    continue
            if social_mode and _social_player_mood(row, context):
                continue
            if not is_allowed_analyst_attribute(attr_key):
                continue
            if attr_key.lower().startswith("knowledge.") and context:
                from engine.analyst.epistemic_context import authored_secret_id_map

                slug = attr_key.split(".", 1)[1].strip() if "." in attr_key else ""
                canon_sid = authored_secret_id_map(context).get(slug.lower()) if slug else None
                if canon_sid:
                    sd_norm = {
                        "type": "secret_discover",
                        "entity": row.get("entity"),
                        "secret_id": canon_sid,
                        "confidence": row.get("confidence", 1.0),
                    }
                    sd_val = _validate_change_item(sd_norm)
                    if sd_val is not None:
                        parsed.append(sd_val.model_dump())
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
        from engine.analyst.attributes import fill_attribute_baselines

        fill_attribute_baselines(parsed, db_state)
    return cap_extractions(parsed)


def _social_player_mood(row: Dict[str, Any], context: Optional[Dict[str, Any]]) -> bool:
    """Drop mood writes that target the session player. NPC mood stays."""
    from engine.analyst.attributes import is_mood_attribute

    attr_key = str(row.get("attribute") or "").strip()
    if not is_mood_attribute(attr_key):
        return False
    if not isinstance(context, dict):
        return False
    from engine.analyst.validate import _is_player_owned_mood

    return _is_player_owned_mood(row, context)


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


def material_empty_retry_feedback(material: Optional[Dict[str, Any]]) -> str:
    """One-shot prompt when a material turn extracted no changes."""
    reason = str((material or {}).get("reason") or "material").strip() or "material"
    return (
        f"MATERIAL TURN ({reason}): the prior extract returned {{\"changes\":[]}}. "
        "Do not return empty. Emit 1-3 durable facts from <narrator_response> this turn only "
        "(NPC status.mood on a clear beat, inventory change, new/moved relation, "
        "location.current for a macro-site move, or time_skip with band). "
        "No milestones for arrivals, parties, or mild tension."
    )


def _active_relations_prompt_block(extract_context: Optional[Dict[str, Any]]) -> str:
    if not isinstance(extract_context, dict):
        return ""
    try:
        from engine.memory_store import get_active_relations

        live = get_active_relations(
            extract_context.get("memory_session_id"),
            extract_context,
        )
    except Exception:
        return ""
    lines: List[str] = []
    for row in live or []:
        if not isinstance(row, dict):
            continue
        sub = str(row.get("subject") or "").strip()
        pred = str(row.get("predicate") or "").strip()
        obj = str(row.get("object") or "").strip()
        if not sub or not pred or not obj:
            continue
        try:
            strength = float(row.get("strength") if row.get("strength") not in (None, "") else 0.5)
        except (TypeError, ValueError):
            strength = 0.5
        valence = str(row.get("valence") or "neutral").strip() or "neutral"
        lines.append(f"- {sub} {pred} {obj} (strength {strength:.2f}, {valence})")
    if not lines:
        return ""
    return "\nACTIVE RELATIONS (omit unchanged edges):\n" + "\n".join(lines) + "\n"


def _travel_already_applied_hint(extract_context: Optional[Dict[str, Any]]) -> str:
    if not isinstance(extract_context, dict):
        return ""
    try:
        from engine.location.resolve import scene_committed_this_turn

        if not scene_committed_this_turn(extract_context):
            return ""
    except Exception:
        return ""
    return (
        "Player macro location was already applied this turn — omit redundant location.current.\n"
    )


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
        from engine.analyst.attributes import (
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
            f"\nSCENE ROSTER (present this turn  -  may change attributes, vitals, relations): {', '.join(roster)}.\n"
            "Do NOT copy names from this prompt template. Do NOT invent characters not in the message.\n"
        )

    world_line = ""
    if world_roster:
        world_line = (
            f"\nOFF-SCREEN CHARACTERS (in the world, not in SCENE ROSTER): {', '.join(world_roster)}.\n"
            "You may reference them for relations or knowledge if the message supports it. "
            "Do not invent new people. Do not record who walked in or out of the room; "
            "only durable inventory, relations, knowledge, itinerary, and similar facts from this turn.\n"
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
            f"- {row.get('entity')}: {row.get('agenda_key')}  -  {row.get('goal')}"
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
    feedback = (retry_feedback or "").strip()
    if feedback:
        if feedback.startswith("MATERIAL TURN"):
            retry_block = f"\n{feedback}\n"
        else:
            retry_block = (
                "\nCORRECTIVE RETRY  -  prior extract rejected. Fix contradicted items; do not repeat bad deltas.\n"
                f"{feedback}\n"
            )

    mode = str(extraction_mode or "combat").strip().lower()
    social_turn = mode == "social"

    epistemic_block = ""
    has_secrets = False
    has_nce_lore = False
    if isinstance(extract_context, dict):
        from engine.analyst.epistemic_context import (
            build_nce_lore_prompt_block,
            build_secrets_prompt_block,
            nce_lore_catalog,
            authored_secret_catalog,
        )

        has_secrets = bool(authored_secret_catalog(extract_context))
        has_nce_lore = bool(nce_lore_catalog(extract_context))
        epistemic_block = build_secrets_prompt_block(extract_context) + build_nce_lore_prompt_block(
            extract_context
        )

    type_lines = [
        'attribute (allowlisted keys; max '
        f'{MAX_ATTRIBUTE_CHANGES_PER_TURN}; includes status.mood and location.current)',
        'relation (lasting social edge only - not mood; omit unchanged subject/predicate/object)',
        'complete_agenda (authored arc finished on-screen; entity + agenda_key; max 2)',
        'itinerary (set_stops / complete_stop / clear; max 2; labels from prose)',
        'milestone (rare irreversible climax only - not arrivals, parties, or mild tension)',
        'time_skip (performed elapsed time: band id + optional day_delta/weekday; never minutes)',
    ]
    if has_secrets:
        type_lines.append(
            "secret_discover (authored secret revealed to a character; entity + secret_id verbatim; max 1)"
        )
    if has_nce_lore:
        type_lines.append(
            "lore_invalidate (permanently contradict authored NCE entry; prefer entry_ids; max 1)"
        )
    if not social_turn:
        type_lines.insert(
            0,
            'vitals_delta (residual injury not already applied by combat math; max 2)',
        )

    attr_keys = (
        "status.mood (NPCs only), status.condition, status.form, location.current, "
        "inventory.<item_id> bool (true gain / false|0 loss), knowledge.<topic> (wide durable facts; "
        "not authored secret ids — use secret_discover for those), "
        "technique.<id>.level, technique.<id>.unlock (true grant / false revoke unlocked only)"
    )

    mood_rule = get_prompt_library_section(
        "analyst_mood_base",
        default=(
            "MOOD: Emit status.mood only for NPCs on a clear emotional beat. "
            "Never write the player character's mood. Still extract inventory, "
            "location, and techniques when the narration shows them. "
            "Milestones only for irreversible climaxes — not arrivals or party beats."
        ),
    )
    example_changes = (
        '[{"type":"attribute","entity":"<roster name>","attribute":"location.current",'
        '"new_value":"<place>","confidence":0.9}]'
    )
    if social_turn:
        material = (
            extract_context.get("_analyst_material")
            if isinstance(extract_context, dict)
            else None
        )
        if isinstance(material, dict) and material.get("hit"):
            example_note = (
                "Material turn -> emit 1-3 supported changes with real roster names; "
                "do not return empty when narration clearly moved durable state."
            )
        else:
            example_note = (
                "Emit every clear durable delta (location.current, inventory, NPC mood beats, "
                "relations that moved). Use [] only if nothing durable moved."
            )
    else:
        addon = get_prompt_library_section("analyst_mood_combat_addon", default="")
        if addon.strip():
            mood_rule = f"{mood_rule}\n{addon.strip()}"
        example_note = (
            "Combat turn: omit changes already committed by Python vitals. "
            "Emit residual vitals_delta, mood, or other durable deltas the prose still shows."
        )

    frame_note = (
        "The Message may include <canonical_frame>, <recent_history>, <analyst_episodic>, and <current_turn>. "
        "Treat the frame as established truth; extract only deltas the narration actually changes. "
        "Durable inventory/relations need support in <narrator_response> this turn, "
        "or explicit /commands, not player intent alone."
    )

    relations_block = _active_relations_prompt_block(extract_context)
    travel_hint = _travel_already_applied_hint(extract_context)
    vitals_hint = ""
    committed = (
        extract_context.get("_turn_vitals_committed")
        if isinstance(extract_context, dict)
        else None
    )
    if isinstance(committed, dict) and committed and not social_turn:
        vitals_hint = (
            "\nPYTHON VITALS: Combat math already committed this turn for "
            f"{committed}. Do not emit vitals_delta for those entity/kind pairs "
            "unless prose shows additional injury not covered by combat resolution.\n"
        )

    from engine.chrono.bands import CHRONO_BAND_IDS

    time_skip_hint = (
        "\nTIME SKIP: emit only when this turn's user_action + narrator_response perform "
        "elapsed story time (sleep/wake, next morning, counted days later). "
        "Reject plans, invitations, and scheduling. "
        f"Bands: {', '.join(CHRONO_BAND_IDS)}. "
        'Shape: {"type":"time_skip","band":"<id>","day_delta":0,"confidence":0.9} '
        "(optional weekday sunday..saturday). End-state band (wake-up -> morning). "
        "Never minutes_passed or elapsed.\n"
    )

    prompt = f"""Extract durable world-state deltas. Return ONLY {{"changes":[...]}}.
Every change: type + confidence; optional evidence. Invalid names/keys are discarded.
Roster names only (never TargetNPC/Player). Use {{"changes":[]}} only if nothing durable moved.

TYPES:
- """ + "\n- ".join(type_lines) + f"""

ATTRIBUTE KEYS: {attr_keys}
Reuse Known Schema keys verbatim. Skip micro-narration (posture/eyes/grip).
{mood_rule}
{travel_hint}{vitals_hint}{relations_block}{epistemic_block}{roster_line}{world_line}{object_line}{witness_line}{agenda_line}
Known Schema:
{schema_info}
{intent_block}{retry_block}{time_skip_hint}{frame_note}
Message: {message}

{example_note}
{{
  "changes": {example_changes}
}}"""

    from engine.model_context import fit_task_user_prompt, plan_context_pack, task_completion_tokens
    from engine.analyst.schema_context import analyst_extraction_schema_for_turn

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
    from engine.analyst.schema_context import analyst_extraction_schema_for_turn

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
        social_mode=(mode == "social"),
        context=extract_context if isinstance(extract_context, dict) else None,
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
        if str(os.environ.get("ANALYST_LOG_RAW") or "").strip() in ("1", "true", "yes"):
            raw = str(response or "")
            extract_debug["raw_response_preview"] = raw[:8000]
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
        # empty ? intentional {"changes": []}; stay quiet
    return parsed
