import { createContext, useContext, useMemo } from 'react';
import { useChatState } from '../hooks/useChatState';
import { useSlashCommandInput } from '../hooks/useSlashCommandInput';

const PlayContext = createContext(null);

export function PlayProvider({ onNotify, roster = [], children }) {
    const chat = useChatState({ onNotify });
    const slash = useSlashCommandInput({
        input: chat.input,
        setInput: chat.setInput,
        roster,
        characters: chat.characters,
    });

    const value = useMemo(() => ({ ...chat, slash }), [chat, slash]);

    return (
        <PlayContext.Provider value={value}>
            {children}
        </PlayContext.Provider>
    );
}

export function usePlay() {
    const ctx = useContext(PlayContext);
    if (!ctx) {
        throw new Error('usePlay must be used within PlayProvider');
    }
    return ctx;
}
