import { createContext, useContext, useEffect, useMemo, useState } from 'react';
import { loadDirectStatPref } from '../components/play/AdvancedPanel';
import { isPlayNarrow, PLAY_NARROW_MQ } from '../utils/playNarrow';
import {
    loadCustomFont,
    loadFontMode,
    loadProseSize,
    loadSmartBgm,
    loadSmartBgmAutoplay,
} from '../utils/playPreferences';

const LS_PLAY_BG = 'ET_PLAY_BG_DATAURL';

function loadPlayBackground() {
    try {
        return localStorage.getItem(LS_PLAY_BG) || '';
    } catch {
        return '';
    }
}

const PlayPreferencesContext = createContext(null);

export function PlayPreferencesProvider({ children }) {
    const [isDemoMode, setIsDemoMode] = useState(false);
    const [smartBgm, setSmartBgm] = useState(() => loadSmartBgm());
    const [smartBgmAutoplay, setSmartBgmAutoplay] = useState(() => loadSmartBgmAutoplay());
    const [musicMeta, setMusicMeta] = useState({});
    const [leftWingOpen, setLeftWingOpen] = useState(() => !isPlayNarrow());
    const [leftWingTab, setLeftWingTab] = useState('social');
    const [rightWingOpen, setRightWingOpen] = useState(() => !isPlayNarrow());
    const [rightWingTab, setRightWingTab] = useState('vitals');
    const [playTopTab, setPlayTopTab] = useState('chat');
    const [directStatEdit, setDirectStatEdit] = useState(() => loadDirectStatPref());
    const [fontMode, setFontMode] = useState(() => loadFontMode());
    const [customFont, setCustomFont] = useState(() => loadCustomFont());
    const [proseSize, setProseSize] = useState(() => loadProseSize());
    const [viewMode, setViewMode] = useState('reader');
    const [playBackgroundDataUrl, setPlayBackgroundDataUrl] = useState(() => loadPlayBackground());

    useEffect(() => {
        const mq = window.matchMedia(PLAY_NARROW_MQ);
        const sync = () => {
            if (!isPlayNarrow()) return;
            setLeftWingOpen(false);
            setRightWingOpen(false);
        };
        sync();
        mq.addEventListener('change', sync);
        window.addEventListener('resize', sync);
        return () => {
            mq.removeEventListener('change', sync);
            window.removeEventListener('resize', sync);
        };
    }, []);

    const value = useMemo(() => ({
        isDemoMode, setIsDemoMode,
        smartBgm, setSmartBgm,
        smartBgmAutoplay, setSmartBgmAutoplay,
        musicMeta, setMusicMeta,
        leftWingOpen, setLeftWingOpen,
        leftWingTab, setLeftWingTab,
        rightWingOpen, setRightWingOpen,
        rightWingTab, setRightWingTab,
        playTopTab, setPlayTopTab,
        directStatEdit, setDirectStatEdit,
        fontMode, setFontMode,
        customFont, setCustomFont,
        proseSize, setProseSize,
        viewMode, setViewMode,
        playBackgroundDataUrl, setPlayBackgroundDataUrl,
    }), [
        isDemoMode, smartBgm, smartBgmAutoplay, musicMeta,
        leftWingOpen, leftWingTab, rightWingOpen, rightWingTab, playTopTab,
        directStatEdit, fontMode, customFont, proseSize, viewMode, playBackgroundDataUrl,
    ]);

    return (
        <PlayPreferencesContext.Provider value={value}>
            {children}
        </PlayPreferencesContext.Provider>
    );
}

export function usePlayPreferences() {
    const ctx = useContext(PlayPreferencesContext);
    if (!ctx) throw new Error('usePlayPreferences must be used within PlayPreferencesProvider');
    return ctx;
}
