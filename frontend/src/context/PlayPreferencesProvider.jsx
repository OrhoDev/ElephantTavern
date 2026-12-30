import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from 'react';
import { loadDirectStatPref } from '../components/play/AdvancedPanel';
import { isPlayNarrow, PLAY_NARROW_MQ } from '../utils/playNarrow';
import { API_BASE } from '../utils/apiBase';
import { describeApiError, errorFromResponseBody } from '../utils/apiError';
import { useNotifications } from './NotificationContext';
import { DEFAULT_PROSE_MARKERS, migrateStoredProseMarkers, normalizeProseMarkers } from '../utils/proseMarkers';
import {
    loadCustomFont,
    loadFontMode,
    loadProseColors,
    loadProseSize,
    loadSmartBgm,
    loadSmartBgmAutoplay,
    persistProseColors,
} from '../utils/playPreferences';
import { DEFAULT_PROSE_COLORS } from '../utils/proseColors';
import { applyLook, loadLook, persistLook, watchSystemTheme } from '../utils/look';

const LS_PLAY_BG = 'ET_PLAY_BG_DATAURL';

function loadPlayBackground() {
    try {
        return localStorage.getItem(LS_PLAY_BG) || '';
    } catch {
        return '';
    }
}

const PlayPreferencesContext = createContext(null);
export { PlayPreferencesContext };

export function PlayPreferencesProvider({ children }) {
    const { notify } = useNotifications();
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
    const [look, setLook] = useState(() => loadLook());
    const [viewMode, setViewMode] = useState('reader');
    const [playBackgroundDataUrl, setPlayBackgroundDataUrl] = useState(() => loadPlayBackground());
    const [proseMarkers, setProseMarkersState] = useState(() => ({ ...DEFAULT_PROSE_MARKERS }));
    const [proseColors, setProseColorsState] = useState(() => loadProseColors());
    const confirmedMarkersRef = useRef({ ...DEFAULT_PROSE_MARKERS });
    const markersDirtyRef = useRef(false);
    const markerTimerRef = useRef(null);
    const markerSaveGenRef = useRef(0);

    useEffect(() => {
        applyLook(persistLook(look));
        return watchSystemTheme(() => applyLook(look));
    }, [look]);

    useEffect(() => {
        let cancelled = false;
        fetch(`${API_BASE}/api/settings/prose_markers`)
            .then(async (r) => {
                const data = await r.json().catch(() => ({}));
                if (!r.ok || !data?.markers) {
                    throw new Error(errorFromResponseBody(data, r.status) || 'Could not load prose markers');
                }
                return migrateStoredProseMarkers(data.markers);
            })
            .then((next) => {
                if (cancelled || markersDirtyRef.current) return;
                confirmedMarkersRef.current = next;
                setProseMarkersState(next);
            })
            .catch((err) => {
                if (cancelled) return;
                notify(describeApiError(err, 'Could not load prose markers'), 'error');
            });
        return () => {
            cancelled = true;
        };
    }, [notify]);

    useEffect(() => () => {
        if (markerTimerRef.current) window.clearTimeout(markerTimerRef.current);
    }, []);

    const setProseMarkers = useCallback((next) => {
        const normalized = normalizeProseMarkers(next);
        markersDirtyRef.current = true;
        setProseMarkersState(normalized);
        if (markerTimerRef.current) window.clearTimeout(markerTimerRef.current);
        const gen = ++markerSaveGenRef.current;
        markerTimerRef.current = window.setTimeout(() => {
            markerTimerRef.current = null;
            fetch(`${API_BASE}/api/settings/prose_markers`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ markers: normalized }),
            })
                .then(async (r) => {
                    const data = await r.json().catch(() => ({}));
                    if (gen !== markerSaveGenRef.current) return;
                    if (!r.ok) {
                        markersDirtyRef.current = false;
                        setProseMarkersState(confirmedMarkersRef.current);
                        notify(errorFromResponseBody(data, r.status) || 'Could not save prose markers', 'error');
                        return;
                    }
                    const saved = data?.markers
                        ? migrateStoredProseMarkers(data.markers)
                        : normalized;
                    confirmedMarkersRef.current = saved;
                    markersDirtyRef.current = false;
                    setProseMarkersState((cur) => (
                        JSON.stringify(cur) === JSON.stringify(normalized) ? saved : cur
                    ));
                })
                .catch((err) => {
                    if (gen !== markerSaveGenRef.current) return;
                    markersDirtyRef.current = false;
                    setProseMarkersState(confirmedMarkersRef.current);
                    notify(describeApiError(err, 'Could not save prose markers'), 'error');
                });
        }, 350);
        return normalized;
    }, [notify]);

    const setProseColors = useCallback((next) => {
        const normalized = persistProseColors(next);
        setProseColorsState(normalized);
        return normalized;
    }, []);

    const resetProseColors = useCallback(() => {
        return setProseColors(DEFAULT_PROSE_COLORS);
    }, [setProseColors]);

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
        look, setLook,
        viewMode, setViewMode,
        playBackgroundDataUrl, setPlayBackgroundDataUrl,
        proseMarkers, setProseMarkers,
        proseColors, setProseColors, resetProseColors,
    }), [
        isDemoMode, smartBgm, smartBgmAutoplay, musicMeta,
        leftWingOpen, leftWingTab, rightWingOpen, rightWingTab, playTopTab,
        directStatEdit, fontMode, customFont, proseSize, look, viewMode, playBackgroundDataUrl,
        proseMarkers, setProseMarkers,
        proseColors, setProseColors, resetProseColors,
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
