import json
from typing import Any, Callable, Dict, List, Tuple
from engine.memory_store import get_entity_id_by_name, get_active_attributes, set_attribute, log_event, set_relation, get_active_relations

def _clean_json(text: str) -> str:
    text = text.strip()
    if text.startswith("```json"):
        text = text[7:]
    elif text.startswith("```"):
        text = text[3:]
    if text.endswith("```"):
        text = text[:-3]
    return text.strip()

import re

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

def run_extractor(message: str, relevant_db_state: str, ask_fn: Callable) -> List[Dict[str, Any]]:
    system = "You are a state extraction analyst. Return ONLY a valid JSON array of objects."
    
    # Extract keys from relevant_db_state to provide as a 'Known Schema'
    try:
        db_data = json.loads(relevant_db_state)
        schema_info = ""
        for ent, attrs in db_data.items():
            keys = list(attrs.keys())
            if keys:
                schema_info += f"- {ent} existing keys: {', '.join(keys)}\n"
    except:
        schema_info = "No existing schema keys provided."

    prompt = f"""Extract all state changes, status declarations, or relationship changes from this message.

KEY NAMING RULES (follow strictly):
- Health/energy: vitals.hp, vitals.energy, vitals.max_hp (USE ABSOLUTE NUMBERS based on Known Schema)
- Physical status: status.condition (e.g. "unconscious"), status.form
- Item possession: inventory.<item_name> = true/false (e.g. inventory.golden_key = true)
- Location of entity: location.current = "<place>" (e.g. location.current = "The Vault")
- State of a location/object: status.door, status.locked, status.gate (applied to that entity directly)
- Emotional state: status.emotional_state = "enraged"
- Knowledge: knowledge.<topic> = "<what they learned>"

ABSOLUTE MATH RULE:
If a character takes "30 damage", do NOT return -30. Look at the 'Known Schema' for their current HP (e.g., 100) and return the NEW ABSOLUTE TOTAL (e.g., 70).

SECONDARY EFFECTS:
If a character locks a door or triggers a trap, you MUST extract changes for the location/object entity as well as the character.

Known Schema:
{schema_info}

Message: {message}

Return JSON array of changes:
1. Attribute changes: {{"type": "attribute", "entity": "Cyrus", "attribute": "vitals.hp", "old_value": 100, "new_value": 70, "confidence": 1.0}}
2. Relation changes: {{"type": "relation", "subject": "Lyra", "predicate": "stole_from", "object": "Cyrus", "strength": 1.0, "valence": "negative", "confidence": 0.9}}

Return ONLY a JSON array.
[
  ...
]"""

    response, _, _, _ = ask_fn(prompt, system, temperature=0.2, max_tokens=1024)
    try:
        data = json.loads(_clean_json(response))
        if isinstance(data, list):
            return data
        return []
    except json.JSONDecodeError:
        return []

def run_validator(extraction: Dict[str, Any], current_db_state: Dict[str, Any], ask_fn: Callable) -> str:
    """Returns 'clean', 'contradiction', or 'ambiguous'"""
    ext_type = extraction.get("type", "attribute")
    if ext_type == "relation":
        if not extraction.get("subject") or not extraction.get("predicate") or not extraction.get("object"):
            return 'ambiguous'
        return 'clean'  # Relations are generally clean if properly formatted
        
    entity = extraction.get("entity")
    attribute = extraction.get("attribute")
    new_val = extraction.get("new_value")
    
    if not entity or not attribute:
        return 'ambiguous'
        
    # Heuristic: Health/MP changes are almost always clean narrative transitions
    if any(k in attribute for k in ['health', 'hp', 'energy', 'mp', 'mana']):
        return 'clean'
        
    system = "You are a transition logic validator. Your job is to distinguish between a LOGICAL UPDATE and a FACTUAL CONTRADICTION."
    prompt = f"""Evaluate if this extraction represents a valid transition from the current state.

Extraction: {json.dumps(extraction)}
Current Ground Truth: {json.dumps(current_db_state)}

Rules for CLEAN (Valid Transition):
1. Narrative Flow: The message describes an action that causes the change (e.g., "picks up key", "walks to room", "is hit by blade").
2. State Evolution: Changing a value from NULL/False to True (acquisition) or True to False (loss) is a normal transition, NOT a contradiction, as long as the action is described.
3. Logical Consequence: "Taking damage" naturally reduces HP.
4. Redundancy: If the extraction matches the ground truth, it is CLEAN.

Rules for CONTRADICTION (Impossible State):
1. Physical Impossibility: A character is in two places at once.
2. Missing Requirement: A character uses a specific unique item they definitely do not have and didn't just acquire in this message.
3. Hard Fact Denial: The message flatly denies a hard DB fact without any narrative reason (e.g., saying someone is dead when the DB says they are healthy and no attack occurred).
4. No Hallucinations: Do not 'invent' missing steps to force a match. If a door is locked in DB and the message says it's open without anyone unlocking it, that is a CONTRADICTION.

Return JSON ONLY: {{"status": "clean|contradiction|ambiguous", "reason": "brief explanation"}}"""

    response, _, _, _ = ask_fn(prompt, system, temperature=0.1, max_tokens=100)
    try:
        data = json.loads(_clean_json(response))
        return data.get("status", "ambiguous").lower()
    except json.JSONDecodeError:
        return "ambiguous"

def execute_analyst_pipeline(message: str, context: Dict[str, Any], ask_fn: Callable) -> Dict[str, Any]:
    """Runs the 4-stage Analyst pipeline."""
    session_id = context.get("memory_session_id")
    turn_number = context.get("turn_count", 0)
    
    # Build brief context for classifier
    scene = context.get("scene", "")
    chars = [c["name"] for c in context.get("characters", [])]
    brief_ctx = f"Scene: {scene}. Present: {', '.join(chars)}"
    
    # Stage 1: Classifier
    classification = run_classifier(message, brief_ctx, ask_fn)
    if not classification.get("state_relevant", False) and classification.get("confidence", 0.0) >= 0.85:
        return {"status": "skipped", "reason": "Classifier determined no state change."}
        
    # Build DB state context for extractor
    db_state = {}
    # Include characters
    for c in chars:
        eid = get_entity_id_by_name(c)
        if eid:
            db_state[c] = get_active_attributes(eid)
    
    # Include current scene/location if it exists as an entity
    if scene:
        # Try to find an entity that matches the scene name
        sid = get_entity_id_by_name(scene)
        if sid:
            db_state[scene] = get_active_attributes(sid)

            
    # Stage 2: Extractor
    extractions = run_extractor(message, json.dumps(db_state), ask_fn)
    if not extractions:
        return {"status": "no_extractions"}
        
    results = []
    
    # Stage 3 & 4: Validator and Commit
    for ext in extractions:
        ext_type = ext.get("type", "attribute")
        confidence = ext.get("confidence", 1.0)
        
        if ext_type == "relation":
            subject_name = ext.get("subject")
            predicate = ext.get("predicate")
            object_name = ext.get("object")
            
            if not subject_name or not predicate or not object_name:
                continue
                
            subj_id = get_entity_id_by_name(subject_name)
            obj_id = get_entity_id_by_name(object_name)

            if not subj_id:
                if confidence >= 0.90:
                    subj_id = create_entity(subject_name, 'character')
                    results.append({"type": "system", "text": f"DYNAMICS: Auto-registered subject: {subject_name}"})
            
            if not obj_id:
                if confidence >= 0.90:
                    obj_id = create_entity(object_name, 'character')
                    results.append({"type": "system", "text": f"DYNAMICS: Auto-registered object: {object_name}"})


            if not subj_id or not obj_id:
                continue

                
            validation_status = run_validator(ext, db_state, ask_fn)
            ext["validation_status"] = validation_status
            
            if validation_status == 'contradiction':
                ext["committed"] = False
                ext["flag"] = "contradiction"
                results.append(ext)
                continue
                
            if confidence < 0.60:
                ext["committed"] = False
                ext["flag"] = "uncertain"
                results.append(ext)
                continue
                
            set_relation(
                subject_id=subj_id,
                predicate=predicate,
                object_id=obj_id,
                strength=float(ext.get("strength", 0.5)),
                valence=ext.get("valence", "neutral"),
                memo=ext.get("memo", ""),
                source='analyst',
                session_id=session_id
            )
            ext["committed"] = True
            ext["flag"] = "auto_commit" if confidence >= 0.85 else "commit_with_warning"
            results.append(ext)
            continue
            
        # Attribute extraction
        entity_name = ext.get("entity")
        attribute = ext.get("attribute")
        new_val = ext.get("new_value")
        
        if not entity_name or not attribute:
            continue
            
        eid = get_entity_id_by_name(entity_name)
        if not eid:
            # AUTO-CREATE: If an entity is confidently mentioned but not in DB, create it.
            # This allows the world to expand dynamically (e.g. new NPCs, new items).
            if confidence >= 0.90:
                ent_type = 'character' # Default assumption
                if any(k in attribute for k in ['status.door', 'status.gate', 'location.current']):
                    ent_type = 'location'
                
                eid = create_entity(entity_name, ent_type)
                results.append({"type": "system", "text": f"DYNAMICS: Auto-registered new {ent_type} entity: {entity_name}"})
            else:
                continue

            
        current_entity_state = get_active_attributes(eid)
        
        if str(current_entity_state.get(attribute)) == str(new_val):
            ext["validation_status"] = "clean"
            ext["committed"] = True
            ext["flag"] = "redundant_update"
            results.append(ext)
            continue
            
        # Stage 3: Validate
        # Fast-path: Certain attributes are almost always clean narrative transitions if confidence is high
        is_fastpath = False
        if any(k in attribute for k in ['health', 'hp', 'energy', 'mp', 'mana']):
            is_fastpath = True
        elif attribute.startswith('status.emotional'):
            is_fastpath = True
            
        if is_fastpath and confidence >= 0.85:
            validation_status = 'clean'
        else:
            # Provide the full db_state (all characters/entities in scene) for better context
            validation_status = run_validator(ext, db_state, ask_fn)

        
        ext["validation_status"] = validation_status

        
        if validation_status == 'contradiction':
            ext["committed"] = False
            ext["flag"] = "contradiction"
            results.append(ext)
            continue
            
        if confidence < 0.60:
            ext["committed"] = False
            ext["flag"] = "uncertain"
            results.append(ext)
            continue
            
        if validation_status == 'ambiguous' and confidence < 0.85:
            ext["committed"] = False
            ext["flag"] = "review_needed"
            results.append(ext)
            continue
            
        val_type = 'text'
        if isinstance(new_val, bool): val_type = 'bool'
        elif isinstance(new_val, int): val_type = 'int'
        elif isinstance(new_val, float): val_type = 'float'
        
        set_attribute(
            entity_id=eid,
            key=attribute,
            value=new_val,
            value_type=val_type,
            confidence=confidence,
            source='analyst',
            session_id=session_id,
            turn_number=turn_number
        )
        
        ext["committed"] = True
        if confidence >= 0.85:
            ext["flag"] = "auto_commit"
        else:
            ext["flag"] = "commit_with_warning"
            
        results.append(ext)
        
        
    # Log the event immutably
    log_event(
        session_id=session_id,
        turn_number=turn_number,
        event_type="dialogue",
        content=message,
        extractions={
            "classification": classification,
            "extractions": results
        }
    )
        
    return {
        "status": "completed",
        "classification": classification,
        "extractions": results
    }
