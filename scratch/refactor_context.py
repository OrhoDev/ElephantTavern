import re

def main():
    with open('engine/context.py', 'r', encoding='utf-8') as f:
        content = f.read()

    # Add import get_active_attributes_bulk
    if 'get_active_attributes_bulk' not in content:
        content = content.replace('get_active_attributes,', 'get_active_attributes,\n    get_active_attributes_bulk,')

    # Replace the function body
    func_pattern = r'def _build_deterministic_state_block\(context\) -> str:.*?(?=def _build_character_sheet)'
    
    new_func = """def _build_deterministic_state_block(context) -> str:
    \"\"\"Fetch current attributes for all active characters from the DB.\"\"\"
    if bool(context.get("memory_isolated")):
        return "Character DM memory mode: deterministic world-state graph is isolated."
    chars = context.get("characters") or []
    session_id = context.get("memory_session_id")
    
    agendas_by_name = {}
    if get_active_agendas and session_id:
        agendas = get_active_agendas(session_id)
        for a in agendas:
            agendas_by_name.setdefault(a['entity_name'], []).append(a)
            
    # Bulk fetch entities
    char_eids = {}
    for c in chars:
        name = c.get("name")
        eid = get_entity_id_by_name(name)
        if eid:
            char_eids[name] = eid
            
    bulk_attrs = get_active_attributes_bulk(list(char_eids.values())) if char_eids else {}

    lines = []
    for name, eid in char_eids.items():
        attrs = bulk_attrs.get(eid, {})
        # Filter for relevant vitals/status for the prompt
        vitals = {k.split('.')[-1]: v for k, v in attrs.items() if k.startswith('vitals.')}
        status = {k.split('.')[-1]: v for k, v in attrs.items() if k.startswith('status.')}
        
        attr_str = ", ".join([f"{k}={v}" for k, v in vitals.items()])
        if status:
            attr_str += ", " + ", ".join([f"{k}={v}" for k, v in status.items()])
            
        # Append Agendas
        char_agendas = agendas_by_name.get(name, [])
        for a in char_agendas:
            block_txt = f" (Blocked: {a['blocking_condition']})" if a.get('blocking_condition') else ""
            agenda_str = f"Agenda: {a['goal']} (Progress: {a['progress']}){block_txt}"
            attr_str += f" | {agenda_str}"
            
        # Append Voice
        if get_entity_voice:
            voice = get_entity_voice(eid)
            if voice:
                voice_str = f"Voice [Verbosity={voice.get('verbosity')}, Formality={voice.get('formality')}, Directness={voice.get('directness')}]"
                if voice.get('characteristic'): voice_str += f" Traits: {voice.get('characteristic')}."
                if voice.get('emotional_tell'): voice_str += f" Under stress: {voice.get('emotional_tell')}."
                if voice.get('avoids'): voice_str += f" Avoids: {voice.get('avoids')}."
                attr_str += f"\\n  - {voice_str}"

        # Append Memos
        if get_entity_memos:
            memos = get_entity_memos(eid)
            for m in memos:
                attr_str += f"\\n  - Memo regarding {m.get('object_name')}: {m.get('memo')}"
        
        if attr_str:
            lines.append(f"[{name}] {attr_str}")
            
    if not lines:
        return "No deterministic state tracked."
    return "\\n".join(lines)

"""

    content = re.sub(func_pattern, new_func, content, flags=re.DOTALL)
    
    with open('engine/context.py', 'w', encoding='utf-8') as f:
        f.write(content)

if __name__ == '__main__':
    main()
