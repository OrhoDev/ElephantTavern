import { useState, useEffect, useCallback, useRef } from 'react';
import localforage from 'localforage';

// Configure stores
const cardsStore = localforage.createInstance({
    name: 'ElephantTavern_Simple',
    storeName: 'cards'
});

const sessionsStore = localforage.createInstance({
    name: 'ElephantTavern_Simple',
    storeName: 'sessions'
});

const settingsStore = localforage.createInstance({
    name: 'ElephantTavern_Simple',
    storeName: 'settings'
});

export function useSimpleChatState() {
    const [cards, setCards] = useState([]);
    const [sessions, setSessions] = useState([]);
    const [activeSession, setActiveSession] = useState(null);
    const [settings, setSettings] = useState({ apiKeys: {} });
    const [loading, setLoading] = useState(true);

    // Initialization: Load everything from localforage
    useEffect(() => {
        let isMounted = true;
        async function loadInitialData() {
            try {
                // Load Cards
                const loadedCards = [];
                await cardsStore.iterate((value, key) => {
                    loadedCards.push({ id: key, ...value });
                });

                // Load Sessions
                const loadedSessions = [];
                await sessionsStore.iterate((value, key) => {
                    loadedSessions.push({ id: key, ...value });
                });

                // Load Settings
                const loadedSettings = await settingsStore.getItem('appSettings') || { apiKeys: {} };

                if (isMounted) {
                    setCards(loadedCards);
                    setSessions(loadedSessions);
                    setSettings(loadedSettings);
                    setLoading(false);
                }
            } catch (error) {
                console.error("Error loading initial data from localforage:", error);
                if (isMounted) setLoading(false);
            }
        }
        loadInitialData();
        return () => { isMounted = false; };
    }, []);

    const saveSettings = useCallback(async (newSettings) => {
        const merged = { ...settings, ...newSettings };
        await settingsStore.setItem('appSettings', merged);
        setSettings(merged);
    }, [settings]);

    const importCard = useCallback(async (cardData) => {
        const id = cardData.name || `char_${Date.now()}`; // basic ID generation
        await cardsStore.setItem(id, cardData);
        setCards(prev => {
            const exists = prev.findIndex(c => c.id === id);
            if (exists >= 0) {
                const next = [...prev];
                next[exists] = { id, ...cardData };
                return next;
            }
            return [...prev, { id, ...cardData }];
        });
        return id;
    }, []);

    const startSession = useCallback(async (characterId, userChar) => {
        const sessionId = `simplesession_${Date.now()}`;
        const newSession = {
            session_id: sessionId,
            world_id: null,
            target_character_id: characterId,
            user_character: userChar || 'User',
            turn_log: []
        };
        await sessionsStore.setItem(sessionId, newSession);
        setSessions(prev => [...prev, newSession]);
        setActiveSession(newSession);
        return sessionId;
    }, []);

    const loadSession = useCallback(async (sessionId) => {
        const session = await sessionsStore.getItem(sessionId);
        if (session) {
            setActiveSession(session);
        }
    }, []);

    const addTurnToSession = useCallback(async (turnData) => {
        if (!activeSession) return;
        
        // Match the portable schema
        const newTurn = {
            turn_number: activeSession.turn_log.length + 1,
            user_input: turnData.user_input || '',
            panels: turnData.panels || [],
            diagnostics: {
                llm_stages: ['narrator'],
                referee_skip: 'simple_mode',
                analyst_skip: 'simple_mode',
                prompt_blocks: turnData.prompt_blocks || {}
            },
            vitals_delta: null,
            _runtime: { nce_active: turnData.nce_active || [] }
        };

        const updatedSession = {
            ...activeSession,
            turn_log: [...activeSession.turn_log, newTurn]
        };

        await sessionsStore.setItem(activeSession.session_id, updatedSession);
        setActiveSession(updatedSession);
        
        // update sessions array
        setSessions(prev => prev.map(s => s.session_id === updatedSession.session_id ? updatedSession : s));
    }, [activeSession]);

    const clearSessions = useCallback(async () => {
        await sessionsStore.clear();
        setSessions([]);
        setActiveSession(null);
    }, []);

    return {
        cards,
        sessions,
        activeSession,
        settings,
        loading,
        importCard,
        startSession,
        loadSession,
        addTurnToSession,
        saveSettings,
        clearSessions
    };
}
