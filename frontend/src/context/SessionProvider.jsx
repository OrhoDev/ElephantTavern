import { createContext, useContext, useMemo, useState } from 'react';
import { ADAPTIVE_SYSTEMS, loadPlayProfile } from '../utils/playProfile';

const SessionContext = createContext(null);

export function SessionProvider({ children }) {
    const [roster, setRoster] = useState([]);
    const [isSetup, setIsSetup] = useState(false);
    const [worldConfig, setWorldConfig] = useState({});
    const [worldName, setWorldName] = useState('');
    const [userChar, setUserChar] = useState('');
    const [userCharLabel, setUserCharLabel] = useState('');
    const [personaId, setPersonaId] = useState('');
    const [npcList, setNpcList] = useState([]);
    const [startChapter, setStartChapter] = useState('');
    const [sessionLabel, setSessionLabel] = useState('');
    const [rosterNonce, setRosterNonce] = useState(0);
    const [setupScene, setSetupScene] = useState('Shibuya Ruins');
    const [playMode, setPlayMode] = useState('api');
    const [tokenEconomyPreset, setTokenEconomyPreset] = useState(() => {
        try {
            return localStorage.getItem('ELEPHANTTAVERN_TOKEN_ECONOMY') || 'off';
        } catch {
            return 'off';
        }
    });
    const [useInventory, setUseInventory] = useState(true);
    const [playProfile, setPlayProfile] = useState(() => loadPlayProfile());
    const [sessionSystems, setSessionSystems] = useState(() => ({ ...ADAPTIVE_SYSTEMS }));
    const [initError, setInitError] = useState('');

    const value = useMemo(() => ({
        roster, setRoster,
        isSetup, setIsSetup,
        worldConfig, setWorldConfig,
        worldName, setWorldName,
        userChar, setUserChar,
        userCharLabel, setUserCharLabel,
        personaId, setPersonaId,
        npcList, setNpcList,
        startChapter, setStartChapter,
        sessionLabel, setSessionLabel,
        rosterNonce, setRosterNonce,
        setupScene, setSetupScene,
        playMode, setPlayMode,
        tokenEconomyPreset, setTokenEconomyPreset,
        useInventory, setUseInventory,
        playProfile, setPlayProfile,
        sessionSystems, setSessionSystems,
        initError, setInitError,
    }), [
        roster, isSetup, worldConfig, worldName, userChar, userCharLabel, personaId,
        npcList, startChapter, sessionLabel, rosterNonce, setupScene, playMode,
        tokenEconomyPreset, useInventory, playProfile, sessionSystems, initError,
    ]);

    return (
        <SessionContext.Provider value={value}>
            {children}
        </SessionContext.Provider>
    );
}

export function useSession() {
    const ctx = useContext(SessionContext);
    if (!ctx) throw new Error('useSession must be used within SessionProvider');
    return ctx;
}
