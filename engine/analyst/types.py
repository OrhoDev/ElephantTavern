import re
from typing import Any, List, Union, Literal, Optional
from pydantic import BaseModel, Field, ValidationError


def _clean_json(text: str) -> str:
    text = str(text or "").strip()
    if text.startswith("```json"):
        text = text[7:]
    elif text.startswith("```"):
        text = text[3:]
    if text.endswith("```"):
        text = text[:-3]
    text = text.strip()
    if text.startswith("{") or text.startswith("["):
        return text
    start_obj = text.find("{")
    start_arr = text.find("[")
    starts = [i for i in (start_obj, start_arr) if i >= 0]
    if not starts:
        return text
    start = min(starts)
    closer = "}" if text[start] == "{" else "]"
    end = text.rfind(closer)
    if end > start:
        return text[start : end + 1].strip()
    return text


_PLACEHOLDER_ENTITY_NAMES = frozenset({
    "targetnpc",
    "target_npc",
    "player",
    "user",
    "npc",
    "character",
})


def _contains_placeholder_entity(*names: Any, known: Optional[frozenset] = None) -> bool:
    """True when a name is template boilerplate rather than a real entity.

    A blocklisted token is still legitimate when it is the actual name of an
    entity in this scene (a character genuinely called "Player"), so `known`
    overrides the blocklist.
    """
    for raw in names:
        token = str(raw or "").strip().lower()
        if token in _PLACEHOLDER_ENTITY_NAMES and token not in (known or frozenset()):
            return True
    return False


def _milestone_uses_template_names(content: str) -> bool:
    low = str(content or "").lower()
    if "targetnpc" in low or "target_npc" in low:
        return True
    return bool(re.search(r"\bplayer\b", low))


_TYPE_ALIASES = {
    "attribute": "attribute",
    "inventory": "attribute",
    "item": "attribute",
    "item_gain": "attribute",
    "item gain": "attribute",
    "pickup": "attribute",
    "item_loss": "attribute",
    "item loss": "attribute",
    "state": "attribute",
    "state change": "attribute",
    "state_change": "attribute",
    "status": "attribute",
    "status declaration": "attribute",
    "status_declaration": "attribute",
    "relation": "relation",
    "relationship": "relation",
    "relationship change": "relation",
    "relationship_change": "relation",
    "milestone": "milestone",
    "hard milestone": "milestone",
    "hard_milestone": "milestone",
    "event": "milestone",
    "complete_agenda": "complete_agenda",
    "complete agenda": "complete_agenda",
    "agenda_complete": "complete_agenda",
    "lore_invalidate": "lore_invalidate",
    "lore invalidate": "lore_invalidate",
    "lore_mute": "lore_invalidate",
    "lore mute": "lore_invalidate",
    "secret_discover": "secret_discover",
    "secret discover": "secret_discover",
    "discover_secret": "secret_discover",
    "secret_invent": "secret_invent",
    "secret invent": "secret_invent",
    "invent_secret": "secret_invent",
    "secret": "secret_invent",
    "cipher": "secret_invent",
    "password": "secret_invent",
    "watchword": "secret_invent",
    "new_secret": "secret_invent",
    "vitals_delta": "vitals_delta",
    "vitals": "vitals_delta",
    "vitals delta": "vitals_delta",
    "combat_state": "combat_state",
    "combat state": "combat_state",
    "session_flag": "combat_state",
    "spawn_entity": "spawn_entity",
    "spawn entity": "spawn_entity",
    "spawn": "spawn_entity",
    "despawn_entity": "despawn_entity",
    "despawn entity": "despawn_entity",
    "despawn": "despawn_entity",
    "remove_entity": "despawn_entity",
    "time_skip": "time_skip",
    "time skip": "time_skip",
    "timeskip": "time_skip",
    "itinerary": "itinerary",
    "travel plan": "itinerary",
    "set_stops": "itinerary",
    "promise": "promise",
    "commitment": "promise",
    "oath": "promise",
    "storyline": "storyline",
}


_SECRET_BODY_KEYS = (
    "body",
    "secret",
    "text",
    "fact",
    "cipher",
    "password",
    "watchword",
    "phrase",
)


def _secret_payload_body(item: dict) -> str:
    for key in _SECRET_BODY_KEYS:
        text = str(item.get(key) or "").strip()
        if text:
            return text
    return ""


def _infer_change_type(item: dict) -> Optional[str]:
    raw_type = str(item.get("type") or "").strip().lower()
    if raw_type == "cast":
        move = str(item.get("move") or "").strip().lower()
        return {"arrived": "spawn_entity", "left": "despawn_entity"}.get(move)
    if raw_type in _TYPE_ALIASES:
        return _TYPE_ALIASES[raw_type]
    if item.get("what") and (item.get("who") or item.get("from")) and (
        item.get("with") or item.get("other") or item.get("to")
    ):
        return "promise"
    if item.get("secret_id") and (item.get("entity") or item.get("entity_name")):
        return "secret_discover"
    secret_body = _secret_payload_body(item)
    explicit_holder = (
        item.get("audiences")
        or item.get("audience")
        or item.get("heard_by")
        or item.get("who")
        or item.get("about")
    )
    specific_secret = any(
        str(item.get(key) or "").strip()
        for key in ("body", "secret", "fact", "cipher", "password", "watchword", "phrase")
    )
    if secret_body and explicit_holder:
        return "secret_invent"
    if specific_secret and (item.get("entity") or item.get("entity_name")):
        return "secret_invent"
    if item.get("agenda_key") and (item.get("entity") or item.get("entity_name")):
        return "complete_agenda"
    if item.get("content") or item.get("description") or item.get("milestone"):
        return "milestone"
    if item.get("subject") or item.get("predicate") or item.get("object"):
        return "relation"
    if item.get("impact_severity") is not None or item.get("hp_delta") is not None:
        return "vitals_delta"
    if item.get("band") or item.get("minutes_passed") is not None or item.get("elapsed"):
        return "time_skip"
    if item.get("combat_active") is not None:
        return "combat_state"
    if str(item.get("type") or "").strip().lower() in {"spawn_entity", "despawn_entity"}:
        return str(item.get("type") or "").strip().lower()
    if item.get("entity_id") and not item.get("attribute") and not item.get("impact_severity"):
        raw = str(item.get("type") or "").strip().lower()
        if raw in {"spawn_entity", "despawn_entity"}:
            return raw
    if item.get("action") in {"set_stops", "complete_stop", "clear"} and item.get("type") in {
        "itinerary",
        "",
        None,
    }:
        return "itinerary"
    if str(item.get("type") or "").strip().lower() == "itinerary":
        return "itinerary"
    if item.get("entity") or item.get("entity_name") or item.get("attribute") or item.get("key"):
        return "attribute"
    return None


_FACT_KEY = re.compile(r"^(?:knowledge|inventory|status|location|profile|alias)\.\S+$", re.I)


def spread_change_item(item: Any) -> List[Any]:
    """Read the ways a model without schema support writes a plain fact.

    ``{"entity": E, "path": "knowledge.home", "value": V}``, ``{"entity": E,
    "knowledge.home": V}``, ``{"entity": E, "knowledge": {"home": V}}`` and
    ``{"type": "knowledge", "subject": E, "predicate": "home", "value": V}`` all
    mean the same attribute.
    """
    if not isinstance(item, dict):
        return [item]
    who = item.get("entity") or item.get("entity_name") or item.get("subject")
    if not who or item.get("attribute") or item.get("key") or item.get("field"):
        return [item]
    facts: List[tuple] = []
    value = item.get("new_value", item.get("value"))
    raw_type = str(item.get("type") or "").strip().lower()
    if _FACT_KEY.match(str(item.get("path") or "")) and value is not None:
        facts.append((item["path"], value))
    elif raw_type == "knowledge" and item.get("predicate") and value is not None:
        facts.append((f"knowledge.{item['predicate']}", value))
    elif raw_type in {"", "attribute", "knowledge", "inventory", "status"}:
        for key, val in item.items():
            if _FACT_KEY.match(str(key)):
                facts.append((key, val))
            elif key in {"knowledge", "inventory", "status", "alias"} and isinstance(val, dict):
                facts.extend((f"{key}.{sub}", v) for sub, v in val.items())
    rows = [
        {
            "type": "attribute",
            "entity": who,
            "attribute": str(key),
            "new_value": val,
            "confidence": item.get("confidence", 1.0),
        }
        for key, val in facts
        if isinstance(val, (str, int, float, bool))
    ]
    return rows or [item]


def _normalize_change_item(item: Any) -> Optional[dict]:
    if not isinstance(item, dict):
        return None

    norm = dict(item)
    canonical = _infer_change_type(norm)
    if not canonical:
        return None
    norm["type"] = canonical

    if canonical == "attribute":
        raw_type = str(item.get("type") or "").strip().lower()
        norm["entity"] = (
            norm.get("entity")
            or norm.get("entity_name")
            or norm.get("name")
            or norm.get("subject")
            or norm.get("holder")
            or norm.get("who")
        )
        norm["attribute"] = norm.get("attribute") or norm.get("key") or norm.get("field")
        if not norm.get("attribute") and raw_type in {
            "inventory",
            "item",
            "item_gain",
            "item gain",
            "pickup",
            "item_loss",
            "item loss",
        }:
            item_id = (
                norm.get("id")
                or norm.get("item")
                or norm.get("item_id")
                or norm.get("object")
            )
            from engine.inventory import ascii_slug

            slug = ascii_slug(item_id, sep="_", limit=60)
            if slug:
                norm["attribute"] = f"inventory.{slug}"
        if norm.get("new_value") is None and "value" in norm:
            norm["new_value"] = norm.get("value")
        if (
            norm.get("new_value") is None
            and raw_type in {"item_loss", "item loss"}
        ):
            norm["new_value"] = False
        if norm.get("old_value") is None and "previous_value" in norm:
            norm["old_value"] = norm.get("previous_value")
    elif canonical == "relation":
        norm["subject"] = norm.get("subject") or norm.get("entity") or norm.get("from")
        norm["predicate"] = norm.get("predicate") or norm.get("relation") or norm.get("relationship")
        norm["object"] = norm.get("object") or norm.get("target") or norm.get("to")
        raw_strength = norm.get("strength")
        if raw_strength is not None:
            try:
                norm["strength"] = float(raw_strength)
            except (TypeError, ValueError):
                norm.pop("strength", None)
        raw_valence = norm.get("valence")
        if isinstance(raw_valence, str):
            norm["valence"] = raw_valence.strip() or "neutral"
        elif raw_valence is not None:
            try:
                score = float(raw_valence)
            except (TypeError, ValueError):
                norm.pop("valence", None)
            else:
                if score > 0.5:
                    norm["valence"] = "friendly"
                elif score < -0.5:
                    norm["valence"] = "hostile"
                else:
                    norm["valence"] = "neutral"
    elif canonical == "milestone":
        norm["content"] = (
            norm.get("content")
            or norm.get("description")
            or norm.get("text")
            or norm.get("milestone")
        )
    elif canonical == "complete_agenda":
        norm["entity"] = norm.get("entity") or norm.get("entity_name") or norm.get("name")
        norm["agenda_key"] = str(norm.get("agenda_key") or "").strip().lower()
    elif canonical == "secret_discover":
        norm["entity"] = norm.get("entity") or norm.get("entity_name") or norm.get("name")
        norm["secret_id"] = str(norm.get("secret_id") or norm.get("id") or "").strip()
    elif canonical == "secret_invent":
        norm["about"] = str(
            norm.get("about") or norm.get("subject") or norm.get("entity") or "world"
        ).strip() or "world"
        norm["body"] = _secret_payload_body(norm)
        audiences = norm.get("audiences")
        if audiences is None:
            audiences = (
                norm.get("audience")
                or norm.get("heard_by")
                or norm.get("who")
            )
        if isinstance(audiences, str):
            norm["audiences"] = [part.strip() for part in audiences.replace(";", ",").split(",") if part.strip()]
        elif isinstance(audiences, (list, tuple)):
            norm["audiences"] = [str(part).strip() for part in audiences if str(part).strip()]
        else:
            norm["audiences"] = []
    elif canonical == "lore_invalidate":
        mentions = norm.get("mentions")
        if isinstance(mentions, str):
            norm["mentions"] = [mentions]
        elif mentions is None:
            norm["mentions"] = []
        entry_ids = norm.get("entry_ids")
        if isinstance(entry_ids, str):
            norm["entry_ids"] = [entry_ids]
        elif entry_ids is None:
            norm["entry_ids"] = []
        if not norm.get("mentions") and not norm.get("entry_ids"):
            content = (
                norm.get("content")
                or norm.get("description")
                or norm.get("text")
                or norm.get("reason")
            )
            if content:
                norm["mentions"] = [str(content)]
    elif canonical == "vitals_delta":
        norm["entity"] = (
            norm.get("entity")
            or norm.get("entity_name")
            or norm.get("name")
            or norm.get("target")
        )
        vitals = norm.get("vitals") if isinstance(norm.get("vitals"), dict) else {}
        if norm.get("hp_delta") is None:
            for key in ("hp", "hp_delta", "damage"):
                raw_hp = vitals.get(key) if key in vitals else norm.get(key)
                if raw_hp is None or key == "damage" and raw_hp is True:
                    continue
                try:
                    hp_delta = int(raw_hp)
                except (TypeError, ValueError):
                    continue
                if key == "damage" and hp_delta > 0:
                    hp_delta = -hp_delta
                norm["hp_delta"] = hp_delta
                break
        if not norm.get("ce_delta"):
            raw_ce = vitals.get("ce") if "ce" in vitals else vitals.get("energy")
            if raw_ce is not None:
                try:
                    norm["ce_delta"] = int(raw_ce)
                except (TypeError, ValueError):
                    pass
        if norm.get("impact_severity") is None:
            norm["impact_severity"] = "none"
        try:
            norm["ce_delta"] = int(norm.get("ce_delta") or 0)
        except (TypeError, ValueError):
            norm["ce_delta"] = 0
    elif canonical == "combat_state":
        raw_active = norm.get("combat_active")
        if isinstance(raw_active, bool):
            norm["combat_active"] = raw_active
        elif isinstance(raw_active, str):
            norm["combat_active"] = raw_active.strip().lower() in {"true", "1", "yes", "active", "combat"}
        else:
            norm["combat_active"] = bool(raw_active)
    elif canonical in {"spawn_entity", "despawn_entity"}:
        norm["entity_id"] = (
            norm.get("entity_id")
            or norm.get("entity")
            or norm.get("entity_name")
            or norm.get("name")
        )
        norm["evidence"] = str(norm.get("quote") or norm.get("evidence") or "")
    elif canonical == "time_skip":
        from engine.analyst.time_skip import normalize_time_skip_change

        normalized = normalize_time_skip_change(norm, context=None)
        if not normalized:
            return None
        norm.clear()
        norm.update(normalized)
    elif canonical == "promise":
        norm["who"] = str(
            norm.get("who") or norm.get("from") or norm.get("subject") or ""
        ).strip()
        norm["with"] = str(
            norm.get("with") or norm.get("other") or norm.get("to") or ""
        ).strip()
        norm["what"] = " ".join(str(norm.get("what") or norm.get("content") or "").split())
        status = str(norm.get("status") or "open").strip().lower()
        norm["status"] = status if status in {"open", "kept", "broken", "dropped"} else "open"
    elif canonical == "itinerary":
        norm["action"] = str(norm.get("action") or "").strip().lower()
        stops = norm.get("stops")
        if isinstance(stops, dict):
            norm["stops"] = [stops]
        elif stops is None:
            norm["stops"] = []
        sid = norm.get("stop_id") or norm.get("id")
        if sid is not None:
            norm["stop_id"] = str(sid).strip().lower()

    if norm.get("confidence") is None:
        norm["confidence"] = 1.0
    else:
        try:
            norm["confidence"] = float(norm["confidence"])
        except (TypeError, ValueError):
            norm["confidence"] = 1.0

    return norm


class AttributeChange(BaseModel):
    type: Literal['attribute']
    entity: str
    attribute: str
    old_value: Any = None
    new_value: Any
    confidence: float

class RelationChange(BaseModel):
    type: Literal['relation']
    subject: str
    predicate: str
    object: str
    strength: float = 0.5
    valence: str = 'neutral'
    visibility: Optional[str] = None
    confidence: float
    memo: Optional[str] = None

class MilestoneChange(BaseModel):
    type: Literal['milestone']
    content: str
    confidence: float


class CompleteAgendaChange(BaseModel):
    type: Literal['complete_agenda']
    entity: str
    agenda_key: str
    evidence: Optional[str] = None
    confidence: float


class StorylineChange(BaseModel):
    type: Literal['storyline']
    storyline: str
    effect: Literal['worse', 'better', 'settled']
    evidence: str
    outcome: Optional[str] = None
    confidence: float


class LoreInvalidateChange(BaseModel):
    type: Literal['lore_invalidate']
    mentions: List[str] = Field(default_factory=list)
    entry_ids: List[str] = Field(default_factory=list)
    reason: Optional[str] = None
    confidence: float


class SecretDiscoverChange(BaseModel):
    type: Literal['secret_discover']
    entity: str
    secret_id: str
    confidence: float


class SecretInventChange(BaseModel):
    type: Literal['secret_invent']
    about: str
    body: str
    audiences: List[str] = Field(default_factory=list)
    confidence: float


class VitalsDeltaChange(BaseModel):
    type: Literal['vitals_delta']
    entity: str
    impact_severity: str = "none"
    ce_delta: int = 0
    condition_applied: Optional[str] = None
    condition_removed: Optional[str] = None
    confidence: float


class CombatStateChange(BaseModel):
    type: Literal['combat_state']
    combat_active: bool
    evidence: Optional[str] = None
    confidence: float


class SpawnEntityChange(BaseModel):
    type: Literal['spawn_entity']
    entity_id: str
    confidence: float
    evidence: Optional[str] = None


class DespawnEntityChange(BaseModel):
    type: Literal['despawn_entity']
    entity_id: str
    confidence: float
    evidence: Optional[str] = None


class TimeSkipChange(BaseModel):
    type: Literal['time_skip']
    band: str
    day_delta: int = 0
    weekday: Optional[str] = None
    confidence: float
    evidence: Optional[str] = None


class ItineraryChange(BaseModel):
    type: Literal['itinerary']
    action: str
    stops: List[Any] = Field(default_factory=list)
    stop_id: Optional[str] = None
    confidence: float
    evidence: Optional[str] = None


class PromiseChange(BaseModel):
    type: Literal['promise']
    who: str
    with_: str = Field(..., alias="with")
    what: str
    status: str = "open"
    confidence: float

    model_config = {"populate_by_name": True}


ExtractionChange = Union[
    AttributeChange,
    RelationChange,
    MilestoneChange,
    CompleteAgendaChange,
    LoreInvalidateChange,
    SecretDiscoverChange,
    SecretInventChange,
    VitalsDeltaChange,
    CombatStateChange,
    SpawnEntityChange,
    DespawnEntityChange,
    TimeSkipChange,
    ItineraryChange,
    PromiseChange,
    StorylineChange,
]

class AnalystExtraction(BaseModel):
    changes: List[ExtractionChange] = Field(default_factory=list)


def _validate_change_item(norm: dict) -> Optional[ExtractionChange]:
    try:
        if norm.get("type") == "attribute":
            return AttributeChange.model_validate(norm)
        if norm.get("type") == "relation":
            return RelationChange.model_validate(norm)
        if norm.get("type") == "milestone":
            return MilestoneChange.model_validate(norm)
        if norm.get("type") == "complete_agenda":
            return CompleteAgendaChange.model_validate(norm)
        if norm.get("type") == "storyline":
            return StorylineChange.model_validate(norm)
        if norm.get("type") == "vitals_delta":
            return VitalsDeltaChange.model_validate(norm)
        if norm.get("type") == "combat_state":
            return CombatStateChange.model_validate(norm)
        if norm.get("type") == "spawn_entity":
            return SpawnEntityChange.model_validate(norm)
        if norm.get("type") == "despawn_entity":
            return DespawnEntityChange.model_validate(norm)
        if norm.get("type") == "time_skip":
            return TimeSkipChange.model_validate(norm)
        if norm.get("type") == "itinerary":
            return ItineraryChange.model_validate(norm)
        if norm.get("type") == "promise":
            return PromiseChange.model_validate(norm)
        if norm.get("type") == "lore_invalidate":
            return LoreInvalidateChange.model_validate(norm)
        if norm.get("type") == "secret_discover":
            return SecretDiscoverChange.model_validate(norm)
        if norm.get("type") == "secret_invent":
            return SecretInventChange.model_validate(norm)
    except ValidationError:
        return None
    return None
