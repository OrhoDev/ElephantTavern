import json
from typing import Any, Callable, Dict, List, Optional

from engine.analyst_attributes import (
    is_mood_attribute,
    mood_same_tier,
    requires_validator_llm,
)
from engine.context.runtime import (
    get_analyst_validator_system_prompt,
)
from engine.analyst_schema import (
    analyst_validator_structured_kwargs,
)
from engine.analyst_types import (
    _clean_json,
)


def _skip_validator_llm(
    ext: Dict[str, Any],
    dm_firewall: Optional[set],
    *,
    social_mode: bool = False,
    schema_dynamic: bool = False,
) -> bool:
    """Skip per-extraction validator LLM when already confident (same rule as world Play)."""
    _ = dm_firewall
    if _physical_validator_bypass(ext):
        return True
    if schema_dynamic and social_mode:
        et = str(ext.get("type") or "").strip().lower()
        if et == "vitals_delta":
            try:
                return float(ext.get("confidence") or 0) >= 0.75
            except (TypeError, ValueError):
                return False
        if et == "attribute":
            attr = str(ext.get("attribute") or "").strip().lower()
            if attr.startswith(("status.mood", "inventory.", "location.")):
                try:
                    return float(ext.get("confidence") or 0) >= 0.75
                except (TypeError, ValueError):
                    return False
    if requires_validator_llm(ext):
        return False
    threshold = 0.75 if social_mode else 0.88
    try:
        return float(ext.get("confidence", 0)) >= threshold
    except (TypeError, ValueError):
        return False


PLAYER_MOOD_OWNED_FLAG = "player_mood_owned"


def _extraction_targets_session_player(ext: Dict[str, Any], context: Optional[Dict[str, Any]]) -> bool:
    from engine.context.runtime import get_active_character, is_session_player

    name = str(ext.get("entity") or "").strip()
    if not name or not isinstance(context, dict):
        return False
    target = get_active_character(context, name)
    return bool(target) and is_session_player(target, context)


def _is_player_owned_mood(ext: Dict[str, Any], context: Optional[Dict[str, Any]]) -> bool:
    """True when the analyst proposed a mood write on the human player."""
    if str(ext.get("type") or "").strip().lower() != "attribute":
        return False
    if not is_mood_attribute(ext.get("attribute") or ""):
        return False
    return _extraction_targets_session_player(ext, context)


def _attribute_is_restated(ext: Dict[str, Any], entity_state: Dict[str, Any]) -> bool:
    """True when new_value already matches scoped DB/RAM for this key."""
    if str(ext.get("type") or "").strip().lower() != "attribute":
        return False
    key = str(ext.get("attribute") or "").strip()
    if not key or not isinstance(entity_state, dict) or key not in entity_state:
        return False
    new_val = ext.get("new_value")
    cur = entity_state.get(key)
    if key == "location.current":
        from engine.location_context import same_location_label

        return same_location_label(cur, new_val)
    if is_mood_attribute(key):
        return mood_same_tier(cur, new_val)
    return str(cur).strip().lower() == str(new_val).strip().lower()


def _player_location_ungrounded(
    ext: Dict[str, Any],
    context: Optional[Dict[str, Any]],
    turn_text: str,
) -> bool:
    if str(ext.get("type") or "").strip().lower() != "attribute":
        return False
    if str(ext.get("attribute") or "").strip() != "location.current":
        return False
    if not _extraction_targets_session_player(ext, context):
        return False
    from engine.location_context import player_location_extract_is_actionable

    return not player_location_extract_is_actionable(
        context,
        str(ext.get("new_value") or ""),
        turn_text,
    )


def _location_extract_is_interior(
    ext: Dict[str, Any],
    context: Optional[Dict[str, Any]],
) -> bool:
    """True when the extract is a room/door of the current site, not a site change."""
    if str(ext.get("type") or "").strip().lower() != "attribute":
        return False
    if str(ext.get("attribute") or "").strip() != "location.current":
        return False
    from engine.location_context import should_skip_location_transfer

    return should_skip_location_transfer(str(ext.get("new_value") or ""), context)


def _physical_validator_bypass(ext: Dict[str, Any]) -> bool:
    """
    Physical transitions from the extractor bypass the 8B validator.
    Trust vitals, location.current, inventory.*, mood labels (tier clamp at apply), and time_skip directly.
    """
    change_type = str(ext.get("type") or "").strip().lower()
    attribute_name = str(ext.get("attribute") or "").strip()
    if change_type == "vitals_delta":
        return True
    if change_type == "time_skip":
        return True
    if change_type in {"spawn_entity", "despawn_entity"}:
        return True
    if change_type == "attribute":
        if attribute_name == "location.current":
            return True
        if attribute_name.startswith("inventory."):
            return True
        from engine.analyst_attributes import is_technique_unlock_key

        if is_technique_unlock_key(attribute_name):
            return True
        if is_mood_attribute(attribute_name):
            return True
    return False


def _apply_physical_validator_bypass(ext: Dict[str, Any]) -> None:
    """Mark a physical extraction as validator-clean with extractor-trusted confidence."""
    try:
        ext["confidence"] = max(float(ext.get("confidence", 0.9) or 0), 0.9)
    except (TypeError, ValueError):
        ext["confidence"] = 0.9
    ext["validation_bypass"] = "physical"
    ext["validation_status"] = "clean"


def run_bulk_validator_detailed(
    indexed_extractions: List[tuple[int, Dict[str, Any]]],
    current_db_state: Dict[str, Any],
    ask_fn: Callable,
) -> Dict[int, Dict[str, str]]:
    """Validate many extractions in one LLM call. Returns {index: {status, reason}}."""
    if not indexed_extractions:
        return {}

    payload = [{"id": idx, "extraction": ext} for idx, ext in indexed_extractions]
    system = get_analyst_validator_system_prompt()
    prompt = f"""Evaluate each extraction against the narrative and ground truth.

Ground Truth: {json.dumps(current_db_state)}

Extractions (use each object's "id" as the index in your response):
{json.dumps(payload, indent=2)}

Rules for CLEAN (valid transition):
1. Narrative describes an action that causes the change (pick up, move, damage, social shift).
2. NULL/False → True (acquisition) or True → False (loss) when the message supports it.
3. Redundant match with ground truth is CLEAN.
4. Mood labels must match prose severity (slight → irritated/uneasy; clear conflict → angry/upset;
   furious/devastated only for open rage, violence, or betrayal).

Rules for CONTRADICTION:
1. Physical impossibility (two places at once).
2. Uses a unique item not possessed and not acquired this turn.
3. Denies a hard DB fact without narrative cause.
4. Mood jumps more than one intensity step from ground truth without matching extreme prose.

Rules for RELATION extractions: subject, predicate, and object must be supported by the message.

Return JSON ONLY:
{{"validations": [{{"id": 0, "status": "clean|contradiction|ambiguous", "reason": "brief"}}]}}
"""

    max_tokens = min(768, 96 + 48 * len(indexed_extractions))
    response, _, _, _ = ask_fn(
        prompt,
        system,
        temperature=0.1,
        max_tokens=max_tokens,
        **analyst_validator_structured_kwargs(),
    )
    try:
        data = json.loads(_clean_json(response))
        raw_list = data.get("validations") or data.get("results") or []
        out: Dict[int, Dict[str, str]] = {}
        for item in raw_list:
            if not isinstance(item, dict):
                continue
            idx = item.get("id")
            if idx is None:
                continue
            status = str(item.get("status") or "ambiguous").strip().lower()
            if status not in {"clean", "contradiction", "ambiguous", "error"}:
                status = "ambiguous"
            reason = str(item.get("reason") or "").strip()[:240]
            out[int(idx)] = {"status": status, "reason": reason}
        return out
    except (json.JSONDecodeError, TypeError, ValueError):
        # Fail closed. Mapping this to "ambiguous" used to commit at ≥ 0.60.
        return {
            idx: {"status": "error", "reason": "invalid_json"}
            for idx, _ in indexed_extractions
        }


def run_bulk_validator(
    indexed_extractions: List[tuple[int, Dict[str, Any]]],
    current_db_state: Dict[str, Any],
    ask_fn: Callable,
) -> Dict[int, str]:
    """Validate many extractions in one LLM call. Returns {index: status}."""
    detailed = run_bulk_validator_detailed(indexed_extractions, current_db_state, ask_fn)
    return {idx: str(row.get("status") or "ambiguous") for idx, row in detailed.items()}


def _spawn_is_scheduled(world_key: str, display: str, context: Dict[str, Any]) -> bool:
    """Analyst may confirm occupancy/player summons, not invent arrivals."""
    allowed = context.get("_turn_allowed_spawns") or []
    needles = {
        str(world_key or "").strip().lower(),
        str(display or "").strip().lower(),
    }
    needles.discard("")
    for raw in allowed:
        token = str(raw or "").strip().lower()
        if token and token in needles:
            return True
    return False


def _build_dm_firewall(context: Dict[str, Any]) -> Optional[set]:
    """
    Character DM mode: extra *people* stay off the entity graph. The player,
    target NPC, current scene, and this-turn sandbox places/objects are allowed.
    Returns a lowercased name allowlist, or None if firewall is off.
    """
    from engine.dm_sandbox import is_character_dm_session

    if not is_character_dm_session(context):
        return None
    allowed: set = set()
    target = str(context.get("target_character_name") or "").strip().lower()
    if target:
        allowed.add(target)
    target_id = str(context.get("target_character_id") or "").strip().lower()
    if target_id:
        allowed.add(target_id)
    label = str(context.get("user_character_label") or "").strip().lower()
    if label:
        allowed.add(label)
    user_id = str(context.get("user_character") or "").strip().lower()
    if user_id:
        allowed.add(user_id)
    allowed.add("you")
    scene = str(context.get("scene") or "").strip().lower()
    if scene:
        allowed.add(scene)
    for c in context.get("characters") or []:
        if not isinstance(c, dict):
            continue
        nm = str(c.get("name") or "").strip().lower()
        if nm:
            allowed.add(nm)
    return allowed


def _firewall_blocks(name: str, allowed: Optional[set]) -> bool:
    if allowed is None:
        return False
    n = str(name or "").strip().lower()
    if not n:
        return True
    if n in allowed:
        return False
    # Permit substring match for honorific-style names ("the player", "Maki Zenin").
    for ok in allowed:
        if ok and (n in ok or ok in n):
            return False
    return True


def _firewall_blocks_extra_character(
    name: str,
    allowed: Optional[set],
    place_names: Optional[set] = None,
) -> bool:
    """Block extra people only. Sandbox places/objects stay trackable."""
    n = str(name or "").strip().lower()
    if n and place_names:
        if n in place_names:
            return False
        for place in place_names:
            p = str(place or "").strip().lower()
            if p and (n == p or n in p or p in n):
                return False
    return _firewall_blocks(name, allowed)


def _milestone_outside_dm_roster(content: str, dm_firewall: Optional[set]) -> bool:
    if dm_firewall is None:
        return False
    import re

    for token in re.findall(r"[A-Z][a-z]+(?:\s+[A-Z][a-z]+)?", str(content or "")):
        if _firewall_blocks(token, dm_firewall):
            return True
    return False
