import json
import re
from typing import Any, Callable, Dict, List, Optional

from engine.analyst.attributes import (
    is_mood_attribute,
    mood_same_tier,
    requires_validator_llm,
)
from engine.context.runtime import (
    get_analyst_validator_system_prompt,
)
from engine.analyst.schema import (
    analyst_validator_structured_kwargs,
)
from engine.analyst.types import (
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
        if social_mode and ext.get("confidence") in (None, ""):
            return not requires_validator_llm(ext)
        default_conf = 1.0 if social_mode else 0.0
        return float(ext.get("confidence", default_conf) or default_conf) >= threshold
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
        from engine.location import same_location_label

        return same_location_label(cur, new_val)
    if is_mood_attribute(key):
        return mood_same_tier(cur, new_val)
    return str(cur).strip().lower() == str(new_val).strip().lower()


def _relation_strength(ext: Dict[str, Any]) -> float:
    raw = ext.get("strength")
    if raw in (None, ""):
        return 0.5
    try:
        return float(raw)
    except (TypeError, ValueError):
        return 0.5


def _relation_valence(ext: Dict[str, Any]) -> str:
    return str(ext.get("valence") or "neutral").strip().lower() or "neutral"


def _relation_edge_matches(ext: Dict[str, Any], other: Dict[str, Any]) -> bool:
    sub = str(ext.get("subject") or "").strip().lower()
    obj = str(ext.get("object") or "").strip().lower()
    pred = str(ext.get("predicate") or "").strip().lower()
    if not sub or not obj or not pred:
        return False
    other_sub = str(other.get("subject") or "").strip().lower()
    other_obj = str(other.get("object") or "").strip().lower()
    other_pred = str(other.get("predicate") or "").strip().lower()
    if sub != other_sub or obj != other_obj or pred != other_pred:
        return False
    if abs(_relation_strength(ext) - _relation_strength(other)) > 0.08:
        return False
    return _relation_valence(ext) == _relation_valence(other)


def _relation_is_restated(
    ext: Dict[str, Any],
    context: Optional[Dict[str, Any]],
    session_id: Optional[Any] = None,
    *,
    pending: Optional[List[Dict[str, Any]]] = None,
) -> bool:
    """True when this edge already exists this turn or in the live relation table."""
    if str(ext.get("type") or "").strip().lower() != "relation":
        return False
    for row in pending or []:
        if not isinstance(row, dict) or not row.get("committed"):
            continue
        if str(row.get("type") or "").strip().lower() != "relation":
            continue
        if _relation_edge_matches(ext, row):
            return True
    try:
        from engine.memory_store import get_active_relations

        live = get_active_relations(session_id, context if isinstance(context, dict) else None)
    except Exception:
        live = []
    for row in live or []:
        if isinstance(row, dict) and _relation_edge_matches(ext, row):
            return True
    return False


def _turn_blob_for_location_grounding(
    context: Optional[Dict[str, Any]],
    message: str,
) -> str:
    if isinstance(context, dict):
        ui = context.get("_turn_user_input")
        if ui is not None:
            narr = context.get("_turn_narration") or ""
            blob = f"{ui or ''}\n{narr or ''}".strip()
            if blob:
                return blob
    from engine.analyst.time_skip import _turn_blob_from_analyst_message

    return _turn_blob_from_analyst_message(message, context)


def _location_extract_ungrounded(
    ext: Dict[str, Any],
    context: Optional[Dict[str, Any]],
    message: str,
) -> bool:
    if str(ext.get("type") or "").strip().lower() != "attribute":
        return False
    if str(ext.get("attribute") or "").strip() != "location.current":
        return False
    from engine.location import analyst_location_corroborated, same_location_label
    from engine.presence.roster import resolve_world_entity_key

    turn_text = _turn_blob_for_location_grounding(context, message)
    is_player = _extraction_targets_session_player(ext, context)
    entity_name = str(ext.get("entity") or "").strip()
    new_val = str(ext.get("new_value") or "")
    # Python-scheduled same-site arrival: location stamp is the durable twin of
    # the injected spawn_entity, even when corroboration heuristics are picky.
    if isinstance(context, dict) and same_location_label(context.get("scene"), new_val):
        world_key = resolve_world_entity_key(entity_name, context) or entity_name
        allowed = {
            str(t or "").strip().lower()
            for t in (context.get("_turn_allowed_spawns") or [])
            if str(t or "").strip()
        }
        if world_key.lower() in allowed or entity_name.lower() in allowed:
            return False
    return not analyst_location_corroborated(
        context,
        entity_name,
        new_val,
        turn_text,
        is_player=is_player,
    )


def _player_location_ungrounded(
    ext: Dict[str, Any],
    context: Optional[Dict[str, Any]],
    message: str,
) -> bool:
    """Backward-compatible alias for pipeline imports."""
    return _location_extract_ungrounded(ext, context, message)


def _location_extract_is_interior(
    ext: Dict[str, Any],
    context: Optional[Dict[str, Any]],
) -> bool:
    """True when the extract is a room/door of the current site, not a site change."""
    if str(ext.get("type") or "").strip().lower() != "attribute":
        return False
    if str(ext.get("attribute") or "").strip() != "location.current":
        return False
    from engine.location import same_location_label, should_skip_location_transfer

    new_val = str(ext.get("new_value") or "")
    # Soft Tier-A may already have moved the HUD to this site; that is not an
    # interior skip — the analyst still stamps durable location.current.
    # Same for NPC arrivals that stamp location.current to the live scene
    # (should_skip_location_transfer treats "same as scene" as skip).
    if isinstance(context, dict):
        soft = str(context.get("_soft_travel_label") or "").strip()
        if soft and same_location_label(soft, new_val):
            return False
        scene = str(context.get("scene") or "").strip()
        if scene and same_location_label(scene, new_val):
            return False
    return should_skip_location_transfer(new_val, context)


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
        if attribute_name.startswith("inventory.") or attribute_name.startswith("resources."):
            return True
        from engine.analyst.attributes import is_technique_unlock_key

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

    for token in re.findall(r"[A-Z][a-z]+(?:\s+[A-Z][a-z]+)?", str(content or "")):
        if _firewall_blocks(token, dm_firewall):
            return True
    return False


# Hard story turns — keep these even if the sentence also mentions a party/arrival.
_MILESTONE_CLIMAX_RE = re.compile(
    r"(?ix)\b("
    r"betray(?:s|ed|al)|confess(?:es|ed|ion)?|"
    r"oath|vows?|sworn|promise(?:s|d)?\s+forever|"
    r"dies?|died|death|killed|murder(?:s|ed)?|"
    r"propos(?:es|ed|al)|marri(?:es|ed|age)|divorc(?:es|ed)|"
    r"accept(?:s|ed)?\s+(?:a\s+)?(?:named\s+)?gift|gifted|"
    r"reveal(?:s|ed)|secret\s+is\s+out|"
    r"break(?:s|ing)?\s+up|ends?\s+the\s+(?:relationship|friendship)|"
    r"ultimatum|chooses?\s+sides?|"
    r"never\s+again|lifelong|forever\s+changes"
    r")\b"
)

# Scene logistics / mild social beats — episodic + roster/relations own these.
_MILESTONE_TRIVIAL_RE = re.compile(
    r"(?ix)\b("
    r"arrives?|arrived|arriving|shows?\s+up|showed\s+up|"
    r"slips?\s+into|walks?\s+in(?:to)?|steps?\s+in|comes?\s+in|"
    r"enters?|joins?\s+the\s+(?:party|room|group)|"
    r"at\s+the\s+party|party\s+as|"
    r"confronts?|confrontation|anticipates?\s+conflict|"
    r"standoff|tension\s+(?:rises|builds)|awkward|"
    r"leaves?\s+the\s+(?:room|party|booth|table)|walks?\s+away|"
    r"watches?\s+from|hover(?:s|ing)?\s+nearby"
    r")\b"
)


def milestone_is_trivial_scene_beat(content: str) -> bool:
    """True for arrivals/party/presence beats that should not be durable milestones."""
    text = " ".join(str(content or "").split())
    if not text:
        return True
    if _MILESTONE_CLIMAX_RE.search(text):
        return False
    return bool(_MILESTONE_TRIVIAL_RE.search(text))
