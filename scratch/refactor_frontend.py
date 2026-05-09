import re

def main():
    with open('frontend/src/App.jsx', 'r', encoding='utf-8') as f:
        content = f.read()

    # Add import
    if 'useChatState' not in content:
        content = content.replace("import { useState, useRef, useEffect, useCallback, useMemo } from 'react';", 
                                  "import { useState, useRef, useEffect, useCallback, useMemo } from 'react';\nimport { useChatState } from './hooks/useChatState';")

    # Replace the specific state declarations with useChatState
    state_block = '''
    const {
        turns, setTurns,
        characters, setCharacters,
        scene, setScene,
        input, setInput,
        loading, setLoading,
        turnCount, setTurnCount,
        worldState, setWorldState,
        turnLog, setTurnLog,
        eventLog, setEventLog,
        lastDiagnostics, setLastDiagnostics,
        chronoState, setChronoState,
        globalInventory, setGlobalInventory
    } = useChatState();'''

    def remove_state(content, var_name):
        return re.sub(rf'\s*const \[{var_name}, set{var_name[0].upper() + var_name[1:]}\] = useState\(.*?\);', '', content)

    content = remove_state(content, 'turns')
    content = remove_state(content, 'characters')
    content = remove_state(content, 'scene')
    content = remove_state(content, 'input')
    content = remove_state(content, 'loading')
    content = remove_state(content, 'turnCount')
    content = remove_state(content, 'worldState')
    content = remove_state(content, 'turnLog')
    content = remove_state(content, 'eventLog')
    content = remove_state(content, 'lastDiagnostics')
    content = remove_state(content, 'chronoState')
    content = remove_state(content, 'globalInventory')

    # insert useChatState near the top of App function
    app_idx = content.find('const App = () => {')
    if app_idx != -1:
        insert_pos = content.find('{', app_idx) + 1
        content = content[:insert_pos] + state_block + content[insert_pos:]

    with open('frontend/src/App.jsx', 'w', encoding='utf-8') as f:
        f.write(content)

if __name__ == '__main__':
    main()
