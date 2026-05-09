import re

def refactor_analyst():
    with open('engine/analyst.py', 'r', encoding='utf-8') as f:
        content = f.read()

    # Make sure we import ThreadPoolExecutor and the new bulk functions
    if 'from concurrent.futures import ThreadPoolExecutor' not in content:
        content = content.replace('from engine.memory_store import (', 
                                  'from concurrent.futures import ThreadPoolExecutor\nfrom engine.memory_store import (\n    bulk_set_attributes,\n    bulk_set_relations,\n    get_active_attributes_bulk,')

    # Find execute_analyst_pipeline body
    match = re.search(r'(def execute_analyst_pipeline.*?)(?=\n\n|$)', content, re.DOTALL)
    if not match: return
    
    # Actually, let's just replace the whole function.
    new_func = """def execute_analyst_pipeline(message: str, context: Dict[str, Any], ask_fn: Callable) -> Dict[str, Any]:
    \"\"\"Runs the 4-stage Analyst pipeline.\"\"\"
    session_id = context.get("memory_session_id")
    turn_number = context.get("turn_count", 0)
    
    scene = context.get("scene", "")
    chars = [c["name"] for c in context.get("characters", [])]
    brief_ctx = f"Scene: {scene}. Present: {', '.join(chars)}"
    
    classification = run_classifier(message, brief_ctx, ask_fn)
    if not classification.get("state_relevant", False) and classification.get("confidence", 0.0) >= 0.85:
        return {"status": "skipped", "reason": "Classifier determined no state change."}
        
    db_state = {}
    
    # Use get_active_attributes_bulk to fetch all at once
    char_entities = {}
    for c in chars:
        eid = get_entity_id_by_name(c)
        if eid: char_entities[eid] = c
    if scene:
        sid = get_entity_id_by_name(scene)
        if sid: char_entities[sid] = scene
        
    if char_entities:
        bulk_attrs = get_active_attributes_bulk(list(char_entities.keys()))
        for eid, name in char_entities.items():
            db_state[name] = bulk_attrs.get(eid, {})
            
    extractions = run_extractor(message, json.dumps(db_state), ask_fn)
    if not extractions:
        return {"status": "no_extractions"}
        
    results = []
    attr_changes = []
    rel_changes = []
    
    def validate_extraction(ext):
        ext_type = ext.get("type", "attribute")
        confidence = ext.get("confidence", 1.0)
        
        if ext_type == "relation":
            subject_name = ext.get("subject")
            predicate = ext.get("predicate")
            object_name = ext.get("object")
            
            if not subject_name or not predicate or not object_name:
                return None
                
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
                return None
                
            validation_status = run_validator(ext, db_state, ask_fn)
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
                
            rel_changes.append({
                "subject_id": subj_id,
                "predicate": predicate,
                "object_id": obj_id,
                "strength": float(ext.get("strength", 0.5)),
                "valence": ext.get("valence", "neutral"),
                "memo": ext.get("memo", ""),
                "source": "analyst",
                "session_id": session_id
            })
            ext["committed"] = True
            
            tier = get_confidence_tier(confidence)
            if tier == 'flag':
                ext["flag"] = "commit_with_warning"
            
            results.append(ext)
            
        else:
            entity_name = ext.get("entity")
            attribute = ext.get("attribute")
            new_val = ext.get("new_value")
            
            if not entity_name or not attribute:
                return None
                
            eid = get_entity_id_by_name(entity_name)
            if not eid:
                if confidence >= 0.90:
                    eid = create_entity(entity_name, 'character')
                    results.append({"type": "system", "text": f"DYNAMICS: Auto-registered entity: {entity_name}"})
                else:
                    return None
                    
            validation_status = run_validator(ext, db_state, ask_fn)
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
                
            val_type = 'str'
            if isinstance(new_val, bool): val_type = 'bool'
            elif isinstance(new_val, int): val_type = 'int'
            elif isinstance(new_val, float): val_type = 'float'
            elif isinstance(new_val, dict) or isinstance(new_val, list): val_type = 'json'
            
            attr_changes.append({
                "entity_id": eid,
                "key": attribute,
                "value": new_val if val_type != 'json' else json.dumps(new_val),
                "value_type": val_type,
                "confidence": confidence,
                "source": "analyst",
                "session_id": session_id,
                "turn_number": turn_number
            })
            
            ext["committed"] = True
            
            tier = get_confidence_tier(confidence)
            if tier == 'flag':
                ext["flag"] = "commit_with_warning"
                
            results.append(ext)

    # Run validators in parallel
    with ThreadPoolExecutor(max_workers=5) as executor:
        executor.map(validate_extraction, extractions)
        
    if attr_changes:
        bulk_set_attributes(attr_changes)
    if rel_changes:
        bulk_set_relations(rel_changes)

    log_event(
        event_type="analyst_extraction",
        description=f"Extracted {len(attr_changes)} attributes and {len(rel_changes)} relations.",
        session_id=session_id,
        turn_number=turn_number,
        raw_data=json.dumps({"extractions": extractions, "results": results})
    )
    
    return {"status": "success", "extractions": results}"""

    # We replace from `def execute_analyst_pipeline` to the end of the file.
    new_content = content[:content.find('def execute_analyst_pipeline')] + new_func
    
    with open('engine/analyst.py', 'w', encoding='utf-8') as f:
        f.write(new_content)

if __name__ == '__main__':
    refactor_analyst()
