import json
import re
from typing import Any, Callable, Dict, List, Tuple, Union, Literal, Optional
from pydantic import BaseModel, Field, ValidationError
from engine.analyst_attributes import (
    MAX_ATTRIBUTE_CHANGES_PER_TURN,
    cap_extractions,
    inventory_precondition_conflict,
    is_allowed_analyst_attribute,
    is_location_value_sane,
    requires_validator_llm,
    snap_inventory_key,
)
from engine.ese_apply import apply_ese_ops
from engine.memory_store import (
    create_entity,
    get_entity_id_by_name,
    get_active_attributes,
    log_event,
    get_active_relations,
    get_non_character_entities,
    resolve_entity_attributes_for_context,
)

def _clean_json(text: str) -> str:
    text = text.strip()
    if text.startswith("```json"):
        text = text[7:]
    elif text.startswith("```"):
        text = text[3:]
    if text.endswith("```"):
        text = text[:-3]
    return text.strip()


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
    "lore_invalidate": "lore_invalidate",
    "lore invalidate": "lore_invalidate",
    "lore_mute": "lore_invalidate",
    "lore mute": "lore_invalidate",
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
}


def _infer_change_type(item: dict) -> Optional[str]:
    raw_type = str(item.get("type") or "").strip().lower()
    if raw_type in _TYPE_ALIASES:
        return _TYPE_ALIASES[raw_type]
    if item.get("content") or item.get("description") or item.get("milestone"):
        return "milestone"
    if item.get("subject") or item.get("predicate") or item.get("object"):
        return "relation"
    if item.get("impact_severity") is not None or item.get("hp_delta") is not None:
        return "vitals_delta"
    if item.get("combat_active") is not None:
        return "combat_state"
    if str(item.get("type") or "").strip().lower() in {"spawn_entity", "despawn_entity"}:
        return str(item.get("type") or "").strip().lower()
    if item.get("entity_id") and not item.get("attribute") and not item.get("impact_severity"):
        raw = str(item.get("type") or "").strip().lower()
        if raw in {"spawn_entity", "despawn_entity"}:
            return raw
    if item.get("entity") or item.get("entity_name") or item.get("attribute") or item.get("key"):
        return "attribute"
    return None


def _normalize_change_item(item: Any) -> Optional[dict]:
    if not isinstance(item, dict):
        return None

    norm = dict(item)
    canonical = _infer_change_type(norm)
    if not canonical:
        return None
    norm["type"] = canonical

    if canonical == "attribute":
        norm["entity"] = (
            norm.get("entity")
            or norm.get("entity_name")
            or norm.get("name")
            or norm.get("subject")
        )
        norm["attribute"] = norm.get("attribute") or norm.get("key") or norm.get("field")
        if norm.get("new_value") is None and "value" in norm:
            norm["new_value"] = norm.get("value")
        if norm.get("old_value") is None and "previous_value" in norm:
            norm["old_value"] = norm.get("previous_value")
    elif canonical == "relation":
        norm["subject"] = norm.get("subject") or norm.get("entity") or norm.get("from")
        norm["predicate"] = norm.get("predicate") or norm.get("relation") or norm.get("relationship")
        norm["object"] = norm.get("object") or norm.get("target") or norm.get("to")
    elif canonical == "milestone":
        norm["content"] = (
            norm.get("content")
            or norm.get("description")
            or norm.get("text")
            or norm.get("milestone")
        )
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
        norm["entity"] = norm.get("entity") or norm.get("entity_name") or norm.get("name")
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
    confidence: float
    memo: Optional[str] = None

class MilestoneChange(BaseModel):
    type: Literal['milestone']
    content: str
    confidence: float


class LoreInvalidateChange(BaseModel):
    type: Literal['lore_invalidate']
    mentions: List[str] = Field(default_factory=list)
    entry_ids: List[str] = Field(default_factory=list)
    reason: Optional[str] = None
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


ExtractionChange = Union[
    AttributeChange,
    RelationChange,
    MilestoneChange,
    LoreInvalidateChange,
    VitalsDeltaChange,
    CombatStateChange,
    SpawnEntityChange,
    DespawnEntityChange,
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
        if norm.get("type") == "vitals_delta":
            return VitalsDeltaChange.model_validate(norm)
        if norm.get("type") == "combat_state":
            return CombatStateChange.model_validate(norm)
        if norm.get("type") == "spawn_entity":
            return SpawnEntityChange.model_validate(norm)
        if norm.get("type") == "despawn_entity":
            return DespawnEntityChange.model_validate(norm)
        if norm.get("type") == "lore_invalidate":
            return LoreInvalidateChange.model_validate(norm)
    except ValidationError:
        return None
    return None


def parse_analyst_extraction(
    response: str, known_entities: Optional[List[str]] = None
) -> List[Dict[str, Any]]:
    """Parse extractor JSON with alias normalization; keep valid items only.

    `known_entities` are the real names in play this turn; they exempt a name
    from the template-placeholder blocklist.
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

def run_classifier(message: str, brief_context: str, ask_fn: Callable) -> Dict[str, Any]:
    system = "You are a fast, highly accurate classification system. Return ONLY valid JSON."
    prompt = f"""Determine if this message changes OR describes any world state:
- Physical state (health, location, inventory, status)
- Combat vitals (hits, damage, healing, KO, technique energy cost) — category "combat_vitals"
- Relational state (trust, alliance, hostility)
- Knowledge state (character learns something)
- Condition statements (e.g., 'I am healthy', 'The room is empty') - these are relevant for consistency checks.

Message: {message}
Current context: {brief_context}

Return JSON: {{"state_relevant": bool, "confidence": float, "categories": ["list"]}}"""

    response, _, _, _ = ask_fn(prompt, system, temperature=0.1, max_tokens=100)
    try:
        data = json.loads(_clean_json(response))
        return data
    except json.JSONDecodeError:
        return {"state_relevant": True, "confidence": 0.5, "categories": []}  # Fallback

def _skip_validator_llm(ext: Dict[str, Any], dm_firewall: Optional[set], *, social_mode: bool = False) -> bool:
    """Skip per-extraction validator LLM when prose-first DM or already confident."""
    if dm_firewall is not None:
        return True
    if _physical_validator_bypass(ext):
        return True
    if requires_validator_llm(ext):
        return False
    threshold = 0.75 if social_mode else 0.88
    try:
        return float(ext.get("confidence", 0)) >= threshold
    except (TypeError, ValueError):
        return False


def _physical_validator_bypass(ext: Dict[str, Any]) -> bool:
    """
    Physical transitions from the extractor bypass the 8B validator.
    Trust vitals, location.current, and inventory.* commits directly.
    """
    change_type = str(ext.get("type") or "").strip().lower()
    attribute_name = str(ext.get("attribute") or "").strip()
    if change_type == "vitals_delta":
        return True
    if change_type in {"spawn_entity", "despawn_entity"}:
        return True
    if change_type == "attribute":
        if attribute_name == "location.current":
            return True
        if attribute_name.startswith("inventory."):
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
) -> List[Dict[str, Any]]:
    system = (
        "You are a state extraction analyst. Return ONLY a valid JSON object matching the requested schema.\n"
        "CRITICAL: Never output literal placeholder text like 'TargetNPC' or 'Player'. "
        "You MUST resolve entity names to the actual character names present in the scene roster and message."
    )
    
    # Extract keys from relevant_db_state to provide as a 'Known Schema'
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
            f"\nWORLD ROSTER (spawnable off-screen characters): {', '.join(world_roster)}.\n"
            "Use spawn_entity ONLY for world-roster IDs when prose shows physical arrival into the scene.\n"
            "Use despawn_entity when a character physically leaves the scene (exits, walks away, dismissed).\n"
            "spawn_entity / despawn_entity may reference world-roster IDs NOT in the scene roster.\n"
        )

    roster_spawn_section = """SCENE ROSTER OPS (max 3 spawn + 3 despawn per turn):
- "spawn_entity" — entity_id from WORLD ROSTER when narration shows someone entering/joining the scene this turn.
  Do NOT spawn for: memories, rumors, distant mentions, phone calls, or characters only seen far away.
- "despawn_entity" — entity_id when someone physically leaves the active scene (not death — use vitals_delta for KO).
  evidence: short quote from narrator prose (optional but preferred).
"""

    object_line = ""
    if scene_objects:
        object_line = (
            f"\nSCENE OBJECTS / PLACES (named in this message): {', '.join(scene_objects)}.\n"
            "These may take attribute changes too — use status.condition for their state "
            "(e.g. \"sealed\", \"locked\", \"shattered\", \"burning\").\n"
            "Extract a change for them when the prose alters them, not merely mentions them.\n"
            "Object and place changes are IN ADDITION to character changes — a turn where "
            "someone moves into a room AND seals it yields two changes, one per entity. "
            "Never emit the object change instead of the character change.\n"
        )

    witness_line = ""
    if witnesses:
        witness_line = (
            f"\n<active_witnesses>{', '.join(witnesses)}</active_witnesses>\n"
            "You may only extract attribute, knowledge, vitals_delta, and relation changes for entities "
            "listed in active_witnesses.\n"
            "Do not update off-screen characters' internal state.\n"
            "Relations may reference off-screen objects only when the subject is a witness.\n"
        )

    intent_block = ""
    if (intent_plan or "").strip():
        intent_block = f"\nIntent plan (causal blueprint — validate prose against this):\n{intent_plan.strip()}\n"

    retry_block = ""
    if (retry_feedback or "").strip():
        retry_block = (
            "\nCORRECTIVE RETRY — a prior extraction was rejected as contradiction. "
            "Re-extract carefully. Drop or fix the contradicted items; do not repeat the same bad deltas.\n"
            f"{retry_feedback.strip()}\n"
        )

    mode = str(extraction_mode or "combat").strip().lower()
    social_turn = mode == "social"

    combat_state_section = """COMBAT_STATE (max 1 per turn — session flag, not per-character):
- "combat_state" — set "combat_active" true when a physical fight is actively underway (blows land, weapons clash, techniques resolve with contact).
- Set "combat_active" false when combat clearly ended (stand-down, all threats gone, scene de-escalated to talk).
- Do NOT set true for: talking about fighting, threats, flashbacks, hypothetical brawls, or playful banter without contact.
- evidence: short quote from narrator prose justifying the flag.
"""

    if social_turn:
        vitals_section = """VITALS_DELTA: Only if the narrator describes actual contact/damage this turn (rare on social-routed turns).
If blows landed, extract vitals_delta AND combat_state combat_active:true.
Otherwise omit vitals_delta entirely.
"""
        example_changes = """[
    {{"type": "combat_state", "combat_active": false, "evidence": "They only argued about past fights.", "confidence": 0.9}},
    {{"type": "attribute", "entity": "Ren Carver", "attribute": "status.mood", "old_value": "calm", "new_value": "annoyed", "confidence": 0.9}},
    {{"type": "relation", "subject": "Ren Carver", "predicate": "hostile_toward", "object": "Jordan Reed", "strength": 0.8, "valence": "negative", "confidence": 0.85}}
  ]"""
    else:
        vitals_section = """VITALS_DELTA (max 2 per turn — only when HP/CE/conditions clearly changed in prose):
- "vitals_delta" — entity name + impact_severity, ce_delta (integer; negative = loss)
- condition_applied / condition_removed — string or "none"
- impact_severity: "minor", "medium", "major", "fatal", "none"
- Do NOT extract from vague threats or misses.
"""
        example_changes = """[
    {{"type": "combat_state", "combat_active": true, "evidence": "Kim's drumstick caught him in the ribs.", "confidence": 0.9}},
    {{"type": "vitals_delta", "entity": "Ren Carver", "impact_severity": "medium", "ce_delta": -15, "condition_applied": "none", "condition_removed": "none", "confidence": 0.9}},
    {{"type": "attribute", "entity": "Ren Carver", "attribute": "status.mood", "old_value": "calm", "new_value": "hostile", "confidence": 0.9}},
    {{"type": "attribute", "entity": "Ren Carver", "attribute": "inventory.bone_charm", "old_value": true, "new_value": false, "confidence": 0.9}},
    {{"type": "relation", "subject": "Ren Carver", "predicate": "hostile_toward", "object": "Jordan Reed", "strength": 0.8, "valence": "negative", "confidence": 0.85}}
  ]"""

    type_literals = (
        "- \"spawn_entity\" — add world character to active scene (see SCENE ROSTER OPS)\n"
        "- \"despawn_entity\" — remove character from active scene (see SCENE ROSTER OPS)\n"
        "- \"combat_state\" — session combat flag (see below)\n"
        "- \"attribute\" - only allowlisted entity fields (see below)\n"
        "- \"relation\" - relationship edges between entities present in the scene\n"
        "- \"milestone\" - irreversible story beats worth logging\n"
        "- \"lore_invalidate\" - permanent world changes that retire outdated lore"
    )
    if not social_turn:
        type_literals = "- \"vitals_delta\" - combat HP/CE/condition changes (see below)\n" + type_literals

    prompt = f"""Extract durable world-state deltas from this message.

TYPE FIELD (critical): every change object MUST set "type" to exactly one of these lowercase literals:
{type_literals}

{combat_state_section}
{roster_spawn_section}
{vitals_section}
ALLOWLISTED ATTRIBUTE KEYS ONLY (max {MAX_ATTRIBUTE_CHANGES_PER_TURN} attribute changes total):
- status.mood OR status.emotional_state - coarse mood label (e.g. "hostile", "calm", "enraged")
- status.condition - combat/physical condition (e.g. "unconscious", "bleeding")
- status.form - transformation label if explicit
- location.current - concrete place name ONLY (e.g. "Training hall", "City gate") - never "same location as X"
- inventory.<item_id> - true/false when possession clearly changes
- knowledge.<topic> - short fact learned this turn
- technique.<technique_id>.level - integer skill level when explicitly stated

ALWAYS extract these when the prose states them outright, even alongside a mood change:
- picking up / taking / receiving an item -> inventory.<item_id> new_value true
- dropping / losing / handing over / destroying an item -> inventory.<item_id> new_value false
- an explicit declaration of trust, betrayal, hatred, or allegiance between two named characters -> a "relation" change (not just status.mood)

Reuse an existing key from Known Schema verbatim when one already covers the same thing —
never coin a variant (no "inventory.gold_coins" when "inventory.gold" is on record).

DO NOT extract micro-narration: posture, jaw, neck, hands, eyes, weapon grip, tension, or similar prose detail.
DO NOT invent entity names not in the message. Use names exactly as spoken in the text.
CRITICAL: The JSON example below uses fictional names (Ren Carver, Jordan Reed) only to show shape.
Your output MUST use real names from the scene roster and message — never copy Ren Carver, Jordan Reed, TargetNPC, or Player.
If nothing durable changed, return {{"changes": []}}.

Prefer 0-2 attribute changes on banter turns. Use relations for social shifts when appropriate.
{roster_line}{world_line}{object_line}{witness_line}
Known Schema:
{schema_info}
{intent_block}{retry_block}
Message: {message}

Return JSON object with a single key "changes":
{{
  "changes": {example_changes}
}}"""

    response, _, _, _ = ask_fn(prompt, system, temperature=0.2, max_tokens=512)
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
    if not parsed:
        import logging
        logging.getLogger(__name__).warning(
            "Extraction validation failed: no valid changes after normalization"
        )
    return parsed

def run_validator(extraction: Dict[str, Any], current_db_state: Dict[str, Any], ask_fn: Callable) -> str:
    """Validate a single extraction. Prefer run_bulk_validator when validating multiple items."""
    results = run_bulk_validator([(0, extraction)], current_db_state, ask_fn)
    return results.get(0, "ambiguous")


def run_bulk_validator_detailed(
    indexed_extractions: List[tuple[int, Dict[str, Any]]],
    current_db_state: Dict[str, Any],
    ask_fn: Callable,
) -> Dict[int, Dict[str, str]]:
    """Validate many extractions in one LLM call. Returns {index: {status, reason}}."""
    if not indexed_extractions:
        return {}

    payload = [{"id": idx, "extraction": ext} for idx, ext in indexed_extractions]
    system = "You are a transition logic validator. Return ONLY valid JSON."
    prompt = f"""Evaluate each extraction against the narrative and ground truth.

Ground Truth: {json.dumps(current_db_state)}

Extractions (use each object's "id" as the index in your response):
{json.dumps(payload, indent=2)}

Rules for CLEAN (valid transition):
1. Narrative describes an action that causes the change (pick up, move, damage, social shift).
2. NULL/False → True (acquisition) or True → False (loss) when the message supports it.
3. Redundant match with ground truth is CLEAN.

Rules for CONTRADICTION:
1. Physical impossibility (two places at once).
2. Uses a unique item not possessed and not acquired this turn.
3. Denies a hard DB fact without narrative cause.

Rules for RELATION extractions: subject, predicate, and object must be supported by the message.

Return JSON ONLY:
{{"validations": [{{"id": 0, "status": "clean|contradiction|ambiguous", "reason": "brief"}}]}}
"""

    max_tokens = min(768, 96 + 48 * len(indexed_extractions))
    response, _, _, _ = ask_fn(prompt, system, temperature=0.1, max_tokens=max_tokens)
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
            if status not in {"clean", "contradiction", "ambiguous"}:
                status = "ambiguous"
            reason = str(item.get("reason") or "").strip()[:240]
            out[int(idx)] = {"status": status, "reason": reason}
        return out
    except (json.JSONDecodeError, TypeError, ValueError):
        return {idx: {"status": "ambiguous", "reason": ""} for idx, _ in indexed_extractions}


def run_bulk_validator(
    indexed_extractions: List[tuple[int, Dict[str, Any]]],
    current_db_state: Dict[str, Any],
    ask_fn: Callable,
) -> Dict[int, str]:
    """Validate many extractions in one LLM call. Returns {index: status}."""
    detailed = run_bulk_validator_detailed(indexed_extractions, current_db_state, ask_fn)
    return {idx: str(row.get("status") or "ambiguous") for idx, row in detailed.items()}


def _build_dm_firewall(context: Dict[str, Any]) -> Optional[set]:
    """
    Character DM mode: only the target NPC + the player are allowed as tracked
    entities. Returns a lowercased name allowlist, or None if firewall is off.
    """
    if str(context.get("chat_mode") or "").lower() != "character_dm":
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


def _milestone_outside_dm_roster(content: str, dm_firewall: Optional[set]) -> bool:
    if dm_firewall is None:
        return False
    import re

    for token in re.findall(r"[A-Z][a-z]+(?:\s+[A-Z][a-z]+)?", str(content or "")):
        if _firewall_blocks(token, dm_firewall):
            return True
    return False


def execute_analyst_pipeline(
    message: str,
    context: Dict[str, Any],
    ask_fn: Callable,
    *,
    classifier_ask_fn: Optional[Callable] = None,
    persist_changes: bool = True,
    intent_plan: str = "",
    turn_events: Optional[List[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """Run extract → validate → commit. persist_changes=False skips DB writes."""
    from engine.memory_store import resolve_memory_event_id
    from engine.witness_utils import filter_extractions_by_witnesses, witnesses_from_context

    validator_fn = classifier_ask_fn if classifier_ask_fn is not None else ask_fn

    session_id = resolve_memory_event_id(context)
    turn_number = context.get("turn_count", 0)
    dm_firewall = _build_dm_firewall(context)

    scene = context.get("scene", "")
    chars = [c["name"] for c in context.get("characters", [])]
    turn_witnesses = witnesses_from_context(context)
    context["_turn_witnesses"] = turn_witnesses

    db_state = {}
    char_entities = {}
    for c in chars:
        eid = get_entity_id_by_name(c)
        if eid:
            char_entities[eid] = c
    if scene and dm_firewall is None:
        sid = get_entity_id_by_name(scene)
        if sid:
            char_entities[sid] = scene

    # Places and objects can hold state too, but only when the prose actually
    # names them this turn — never resolved globally, for the same reason the
    # unscoped character lookup was removed (see the relation handler).
    scene_object_entities: Dict[int, str] = {}
    if dm_firewall is None:
        message_lower = str(message or "").lower()
        for obj_name, obj_id in get_non_character_entities().items():
            if obj_id in char_entities:
                continue
            if _entity_named_in_text(str(obj_name), message_lower):
                scene_object_entities[obj_id] = obj_name
    target_entities: Dict[int, str] = {**char_entities, **scene_object_entities}

    world_roster: List[str] = []
    sm = context.get("state_manager")
    if sm is not None:
        scene_keys: set[str] = set()
        for c in context.get("characters") or []:
            if not isinstance(c, dict):
                continue
            cid = str(c.get("character_id") or "").strip().lower()
            if cid:
                scene_keys.add(cid)
            name = str(c.get("name") or "").strip().lower()
            if name:
                scene_keys.add(name)
        for key in getattr(sm, "characters", {}) or {}:
            key_s = str(key).strip()
            if not key_s:
                continue
            if key_s.lower() in scene_keys:
                continue
            world_roster.append(key_s)
        world_roster.sort(key=str.lower)

    if target_entities:
        bulk_attrs = resolve_entity_attributes_for_context(list(target_entities.keys()), context)
        for eid, name in target_entities.items():
            db_state[name] = bulk_attrs.get(eid, {})

    scene_objects = sorted(scene_object_entities.values(), key=str.lower)

    extractions = run_extractor(
        message,
        json.dumps(db_state),
        ask_fn,
        roster=chars,
        witnesses=turn_witnesses,
        intent_plan=intent_plan,
        extraction_mode=str(context.get("_dpr_mode") or "combat").strip().lower(),
        world_roster=world_roster,
        scene_objects=scene_objects,
    )
    extractions = filter_extractions_by_witnesses(
        extractions, turn_witnesses, exempt_entities=scene_objects
    )

    # Keep at most one combat_state; prefer highest confidence.
    combat_states = [e for e in extractions if e.get("type") == "combat_state"]
    if len(combat_states) > 1:
        combat_states.sort(key=lambda x: float(x.get("confidence") or 0), reverse=True)
        keep = combat_states[0]
        extractions = [e for e in extractions if e.get("type") != "combat_state"]
        extractions.insert(0, keep)

    classification = {
        "state_relevant": bool(extractions),
        "confidence": 1.0 if extractions else 0.95,
        "categories": [],
        "source": "extractor",
    }

    if not extractions:
        return {
            "status": "skipped",
            "reason": "Extractor returned no durable changes.",
            "classification": classification,
        }

    from engine.context import get_active_character
    from engine.scene_roster import (
        is_entity_in_active_scene,
        resolve_world_entity_key,
    )

    results = []
    vitals_applied: Dict[str, set] = {}

    social_mode = str(context.get("_dpr_mode") or "combat").strip().lower() == "social"
    te = context.get("token_economy") if isinstance(context.get("token_economy"), dict) else {}

    def _dedupe_combat_state(rows: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        cs = [e for e in rows if e.get("type") == "combat_state"]
        if len(cs) <= 1:
            return rows
        cs.sort(key=lambda x: float(x.get("confidence") or 0), reverse=True)
        keep = cs[0]
        out = [e for e in rows if e.get("type") != "combat_state"]
        out.insert(0, keep)
        return out

    def _build_validation_targets(rows: List[Dict[str, Any]]):
        bypassed: set[int] = set()
        targets: List[tuple[int, Dict[str, Any]]] = []
        for idx, ext in enumerate(rows):
            ext_type = ext.get("type", "attribute")
            if ext_type in {"milestone", "lore_invalidate", "combat_state", "spawn_entity", "despawn_entity"}:
                continue
            if _physical_validator_bypass(ext):
                bypassed.add(idx)
                _apply_physical_validator_bypass(rows[idx])
                continue
            if _skip_validator_llm(ext, dm_firewall, social_mode=social_mode):
                continue
            targets.append((idx, ext))
        return bypassed, targets

    bypassed_indices, validation_targets = _build_validation_targets(extractions)
    validation_detailed = (
        run_bulk_validator_detailed(validation_targets, db_state, validator_fn)
        if validation_targets
        else {}
    )
    validation_map = {
        idx: str(row.get("status") or "ambiguous") for idx, row in validation_detailed.items()
    }

    validate_retry_info: Dict[str, Any] = {"attempted": False}
    if te.get("analyst_validate_retry") and validation_targets:
        contradicted = [
            (idx, ext, validation_detailed.get(idx) or {})
            for idx, ext in validation_targets
            if str((validation_detailed.get(idx) or {}).get("status") or "") == "contradiction"
        ]
        if contradicted:
            feedback_lines = []
            for idx, ext, detail in contradicted[:8]:
                reason = str(detail.get("reason") or "").strip() or "contradiction"
                feedback_lines.append(
                    f"- rejected id={idx} type={ext.get('type')} entity={ext.get('entity') or ext.get('subject') or '?'}: {reason}"
                )
            retry_feedback = "Rejected extractions:\n" + "\n".join(feedback_lines)
            first_contradiction_count = len(contradicted)
            extractions = run_extractor(
                message,
                json.dumps(db_state),
                ask_fn,
                roster=chars,
                witnesses=turn_witnesses,
                intent_plan=intent_plan,
                extraction_mode=str(context.get("_dpr_mode") or "combat").strip().lower(),
                world_roster=world_roster,
                scene_objects=scene_objects,
                retry_feedback=retry_feedback,
            )
            extractions = filter_extractions_by_witnesses(
                extractions, turn_witnesses, exempt_entities=scene_objects
            )
            extractions = _dedupe_combat_state(extractions)
            if not extractions:
                validate_retry_info = {
                    "attempted": True,
                    "triggered_by": ["contradiction"],
                    "first_contradiction_count": first_contradiction_count,
                    "final_validated_count": 0,
                    "empty_after_retry": True,
                }
                return {
                    "status": "skipped",
                    "reason": "Extractor returned no durable changes after validate retry.",
                    "classification": {
                        "state_relevant": False,
                        "confidence": 0.95,
                        "categories": [],
                        "source": "extractor",
                    },
                    "validate_retry": validate_retry_info,
                }
            classification["state_relevant"] = True
            bypassed_indices, validation_targets = _build_validation_targets(extractions)
            validation_detailed = (
                run_bulk_validator_detailed(validation_targets, db_state, validator_fn)
                if validation_targets
                else {}
            )
            validation_map = {
                idx: str(row.get("status") or "ambiguous")
                for idx, row in validation_detailed.items()
            }
            validate_retry_info = {
                "attempted": True,
                "triggered_by": ["contradiction"],
                "first_contradiction_count": first_contradiction_count,
                "final_validated_count": len(validation_targets),
            }

    default_validation = "ambiguous"

    def validation_status_for(idx: int, ext: Dict[str, Any]) -> str:
        if idx in bypassed_indices or _physical_validator_bypass(ext):
            return "clean"
        if _skip_validator_llm(ext, dm_firewall, social_mode=social_mode):
            return "clean"
        return validation_map.get(idx, default_validation)

    def validate_extraction(ext, idx: int):
        ext_type = ext.get("type", "attribute")
        confidence = ext.get("confidence", 1.0)

        if ext.get("flag") == "witness_blocked":
            ext["committed"] = False
            results.append(ext)
            return None

        if ext_type == "combat_state":
            if confidence < 0.60:
                ext["committed"] = False
                ext["flag"] = "uncertain"
                results.append(ext)
                return None
            ext["committed"] = True
            if not persist_changes:
                ext["flag"] = "sandbox_only"
            results.append(ext)
            return None

        if ext_type == "spawn_entity":
            entity_ref = str(ext.get("entity_id") or "").strip()
            if not entity_ref:
                return None
            if confidence < 0.65:
                ext["committed"] = False
                ext["flag"] = "uncertain"
                results.append(ext)
                return None
            world_key = resolve_world_entity_key(entity_ref, context)
            if not world_key:
                ext["committed"] = False
                ext["flag"] = "entity_not_in_world"
                results.append(ext)
                return None
            sm_char = context.get("state_manager")
            display = entity_ref
            if sm_char is not None:
                data = sm_char.get_character(world_key)
                if isinstance(data, dict):
                    display = str(data.get("name") or world_key)
            if dm_firewall is not None and _firewall_blocks(display, dm_firewall):
                ext["committed"] = False
                ext["flag"] = "firewalled"
                results.append(ext)
                return None
            if is_entity_in_active_scene(world_key, context):
                ext["committed"] = False
                ext["flag"] = "already_in_scene"
                results.append(ext)
                return None
            ext["entity_id"] = world_key
            ext["committed"] = True
            if not persist_changes:
                ext["flag"] = "sandbox_only"
            results.append(ext)
            return None

        if ext_type == "despawn_entity":
            entity_ref = str(ext.get("entity_id") or "").strip()
            if not entity_ref:
                return None
            if confidence < 0.65:
                ext["committed"] = False
                ext["flag"] = "uncertain"
                results.append(ext)
                return None
            world_key = resolve_world_entity_key(entity_ref, context)
            target_char = None
            if world_key:
                sm_char = context.get("state_manager")
                if sm_char is not None:
                    data = sm_char.get_character(world_key)
                    if isinstance(data, dict):
                        target_char = get_active_character(
                            context, str(data.get("name") or world_key)
                        )
            if target_char is None:
                target_char = get_active_character(context, entity_ref)
            if target_char is None:
                ext["committed"] = False
                ext["flag"] = "not_in_scene"
                results.append(ext)
                return None
            from engine.context import is_session_player

            if is_session_player(target_char, context):
                ext["committed"] = False
                ext["flag"] = "protected_player"
                results.append(ext)
                return None
            display = str(target_char.get("name") or entity_ref)
            if dm_firewall is not None and _firewall_blocks(display, dm_firewall):
                ext["committed"] = False
                ext["flag"] = "firewalled"
                results.append(ext)
                return None
            ext["entity_id"] = world_key or entity_ref
            ext["committed"] = True
            if not persist_changes:
                ext["flag"] = "sandbox_only"
            results.append(ext)
            return None

        if ext_type == "milestone":
            content = ext.get("content")
            if not content: return None
            if dm_firewall is not None and _milestone_outside_dm_roster(content, dm_firewall):
                ext["committed"] = False
                ext["flag"] = "firewalled"
                results.append(ext)
                return None
            if confidence >= 0.60:
                ext["committed"] = bool(persist_changes)
                if not persist_changes:
                    ext["flag"] = "sandbox_only"
                results.append(ext)
            return None

        if ext_type == "lore_invalidate":
            if confidence < 0.65:
                ext["committed"] = False
                ext["flag"] = "uncertain"
                results.append(ext)
                return None
            mentions = ext.get("mentions") or []
            entry_ids = [str(x).strip() for x in (ext.get("entry_ids") or []) if str(x).strip()]
            sm = context.get("state_manager")
            nce = getattr(sm, "nce", None) if sm is not None else None
            if not entry_ids and nce is not None:
                from engine.nce.session_overrides import apply_lore_mutes, resolve_lore_mentions

                entry_ids = resolve_lore_mentions(nce, mentions)
            reason = str(ext.get("reason") or ext.get("content") or "").strip()
            if not reason and mentions:
                reason = "; ".join(str(m) for m in mentions if str(m).strip())
            if entry_ids and persist_changes:
                from engine.nce.session_overrides import apply_lore_mutes

                applied = apply_lore_mutes(
                    context,
                    entry_ids,
                    int(turn_number or 0),
                    reason=reason or "lore_invalidate",
                    source="analyst",
                )
                ext["muted_entry_ids"] = applied
                ext["committed"] = True
                if session_id:
                    log_event(
                        session_id=session_id,
                        turn_number=turn_number,
                        event_type="lore_invalidate",
                        content=reason or f"Muted NCE entries: {', '.join(applied)}",
                        is_milestone=True,
                        witnesses=turn_witnesses,
                    )
            elif entry_ids:
                ext["muted_entry_ids"] = entry_ids
                ext["committed"] = False
                ext["flag"] = "sandbox_only"
            else:
                ext["committed"] = False
                ext["flag"] = "no_matching_lore"
            results.append(ext)
            return None

        if ext_type == "relation":
            subject_name = ext.get("subject")
            predicate = ext.get("predicate")
            object_name = ext.get("object")
            
            if not subject_name or not predicate or not object_name:
                return None
                
            # Resolve only against the active scene roster (char_entities). Do NOT fall back to a
            # global, unscoped get_entity_id_by_name lookup here: that let a hallucinated/copied
            # name (e.g. a fictional few-shot example name that happens to collide with a real
            # library character) silently mutate an unrelated entity's persistent state.
            subj_id = resolve_entity(subject_name, char_entities)
            obj_id = resolve_entity(object_name, char_entities)

            if dm_firewall is not None and (
                _firewall_blocks(subject_name, dm_firewall)
                or _firewall_blocks(object_name, dm_firewall)
            ):
                ext["committed"] = False
                ext["flag"] = "firewalled"
                results.append(ext)
                return None

            if not subj_id:
                if confidence >= 0.90:
                    subj_id = create_entity(subject_name, 'character')
                    results.append({"type": "system", "text": f"DYNAMICS: Auto-registered subject: {subject_name}"})
            
            if not obj_id:
                if confidence >= 0.90:
                    obj_id = create_entity(object_name, 'character')
                    results.append({"type": "system", "text": f"DYNAMICS: Auto-registered object: {object_name}"})

            if not subj_id or not obj_id:
                return None

            validation_status = validation_status_for(idx, ext)
            ext["validation_status"] = validation_status

            if validation_status == 'contradiction':
                ext["committed"] = False
                ext["flag"] = "contradiction"
                results.append(ext)
                return None

            if confidence < 0.60:
                ext["committed"] = False
                ext["flag"] = "uncertain"
                results.append(ext)
                return None

            ext["_subject_id"] = subj_id
            ext["_object_id"] = obj_id
            ext["committed"] = bool(persist_changes)
            
            tier = get_confidence_tier(confidence)
            if tier == 'flag':
                ext["flag"] = "commit_with_warning"
            if not persist_changes:
                ext["flag"] = "sandbox_only"
            
            results.append(ext)
            return None

        if ext_type == "vitals_delta":
            entity_name = ext.get("entity")
            if not entity_name:
                return None

            if dm_firewall is not None and _firewall_blocks(entity_name, dm_firewall):
                ext["committed"] = False
                ext["flag"] = "firewalled"
                results.append(ext)
                return None

            if confidence < 0.60:
                ext["committed"] = False
                ext["flag"] = "uncertain"
                results.append(ext)
                return None

            target_char = get_active_character(context, entity_name)
            if not target_char:
                ext["committed"] = False
                ext["flag"] = "entity_not_in_scene"
                results.append(ext)
                return None

            ext["committed"] = True
            if not persist_changes:
                ext["flag"] = "sandbox_only"
            results.append(ext)
            return None

        if ext_type == "attribute":
            entity_name = ext.get("entity")
            attribute = ext.get("attribute")
            new_val = ext.get("new_value")
            
            if not entity_name or not attribute:
                return None

            entity_state = db_state.get(str(entity_name)) or {}
            snapped = snap_inventory_key(str(attribute), entity_state.keys())
            if snapped != attribute:
                ext["attribute_as_extracted"] = attribute
                ext["attribute"] = snapped
                attribute = snapped

            conflict = inventory_precondition_conflict(
                str(attribute), ext.get("old_value"), entity_state.get(attribute), new_val
            )
            if conflict:
                ext["committed"] = False
                ext["flag"] = "contradiction"
                ext["validation_status"] = "contradiction"
                ext["contradiction_reason"] = conflict
                results.append(ext)
                return None

            if not is_allowed_analyst_attribute(attribute):
                ext["committed"] = False
                ext["flag"] = "disallowed_key"
                results.append(ext)
                return None

            if str(attribute).startswith("location.") and not is_location_value_sane(new_val):
                ext["committed"] = False
                ext["flag"] = "invalid_location"
                results.append(ext)
                return None
                
            # Scene-scoped resolution only — see relation handler above for why the unscoped
            # get_entity_id_by_name fallback was removed. Includes places/objects the
            # message named this turn.
            eid = resolve_entity(entity_name, target_entities)

            if dm_firewall is not None and _firewall_blocks(entity_name, dm_firewall):
                ext["committed"] = False
                ext["flag"] = "firewalled"
                results.append(ext)
                return None

            if not eid:
                if confidence >= 0.90:
                    eid = create_entity(entity_name, 'character')
                    results.append({"type": "system", "text": f"DYNAMICS: Auto-registered entity: {entity_name}"})
                else:
                    return None

            validation_status = validation_status_for(idx, ext)
            ext["validation_status"] = validation_status

            if validation_status == 'contradiction':
                ext["committed"] = False
                ext["flag"] = "contradiction"
                results.append(ext)
                return None

            if confidence < 0.60:
                ext["committed"] = False
                ext["flag"] = "uncertain"
                results.append(ext)
                return None

            ext["_entity_id"] = eid
            ext["committed"] = bool(persist_changes)
            
            tier = get_confidence_tier(confidence)
            if tier == 'flag':
                ext["flag"] = "commit_with_warning"
            if not persist_changes:
                ext["flag"] = "sandbox_only"
                
            results.append(ext)

    for idx, ext in enumerate(extractions):
        validate_extraction(ext, idx)

    committed_ops = [ext for ext in results if ext.get("committed")]
    ese_out = apply_ese_ops(
        committed_ops,
        context,
        turn_events=turn_events,
        session_id=session_id if persist_changes else None,
        turn_number=turn_number,
        persist_changes=persist_changes,
        char_entities=char_entities,
        turn_witnesses=turn_witnesses,
        social_mode=social_mode,
    )
    for ent, kinds in (ese_out.get("vitals_applied") or {}).items():
        vitals_applied.setdefault(str(ent).strip().lower(), set()).update(kinds)

    return {
        "status": "success",
        "extractions": results,
        "persist_changes": bool(persist_changes),
        "classification": classification,
        "ese_ledger": ese_out,
        "vitals_applied": {k: sorted(v) for k, v in vitals_applied.items()},
        "validation_bypass": {
            "physical_count": len(bypassed_indices),
            "validator_called": bool(validation_targets),
            "validated_count": len(validation_targets),
        },
        "validate_retry": validate_retry_info,
    }