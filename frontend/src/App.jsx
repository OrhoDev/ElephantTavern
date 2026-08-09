import { useState, useEffect, useRef, useCallback, useMemo } from 'react';
import { BrowserRouter, useLocation, useNavigate } from 'react-router-dom';
import { BootstrapProvider, useBootstrap } from './context/BootstrapProvider';
import { usePlay } from './context/PlayProvider';
import { SessionProvider, useSession } from './context/SessionProvider';
import { usePlayPreferences } from './context/PlayPreferencesProvider';
import AppPlayShell from './components/AppPlayShell';
import { writeResumeSessionId, readResumeSessionId, clearResumeSessionId } from './routes/sessionResume';
import PlayChatChrome from './components/play/PlayChatChrome';
import PlayTurnList from './components/play/PlayTurnList';
import { resolveUserDisplayName } from './utils/userDisplayName';
import { getChapterName, chapterNumberFromTurn } from './utils/chapterNames';
import HomeScreen from './home/HomeScreen';
import PlayChatSpinner from './components/play/PlayChatSpinner';
import AdvancedPanel from './components/play/AdvancedPanel';
import { resolvePortraitUrl } from './utils/portraitUrl';
import { migrateCardPortraitScope } from './utils/chatCardPortraits';
import {
    applyPlayPreferences,
    persistCustomFont,
    persistFontMode,
    persistProseSize,
    persistSmartBgm,
    persistSmartBgmAutoplay,
} from './utils/playPreferences';
import GlobalNavbar from './components/nav/GlobalNavbar';
import { ChatGateView, SettingsView } from './views/NavViews';
import Studio from './studio/Studio';
import GhostButton from './components/ui/GhostButton';
import PrimaryButton from './components/ui/PrimaryButton';
import { Icons } from './components/ui/Icons';
import { findCharacterByName } from './components/CharacterHoverTip';
import SimpleModeApp from './simple/SimpleModeApp';
import { useNotifications } from './context/NotificationContext';
import PlayInputZone from './components/play/PlayInputZone';
import JumpToBottomFab from './components/play/JumpToBottomFab';
import { API_BASE } from './utils/apiBase';
import { buildQuickDeployOverrides, persistQuickDeployPrefs } from './utils/quickDeployWorld';
import {
    DM_SYSTEMS,
    PROFILE_CASUAL,
    savePlayProfile,
} from './utils/playProfile';
const LS_PLAY_BG = 'ET_PLAY_BG_DATAURL';
const LS_ET_WORLD_SELECTED = 'ET_WORLD_SELECTED';



function AppContent() {
    const { notify, confirm: modalConfirm, prompt: modalPrompt } = useNotifications();
    const {
        roster, setRoster,
        isSetup, setIsSetup,
        worldConfig, setWorldConfig,
        worldName, setWorldName,
        userChar, setUserChar,
        userCharLabel, setUserCharLabel,
        personaId, setPersonaId,
        npcList, setNpcList,
        startChapter,
        sessionLabel, setSessionLabel,
        rosterNonce, setRosterNonce,
        setupScene, setSetupScene,
        playMode, setPlayMode,
        tokenEconomyPreset, setTokenEconomyPreset,
        useInventory, setUseInventory,
        playProfile, setPlayProfile,
        sessionSystems, setSessionSystems,
        initError, setInitError,
    } = useSession();
    const {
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
    } = usePlayPreferences();

    const {
        turns,
        characters,
        scene, setScene,
        input,
        loading,
        turnCount,
        worldState,
        turnLog,
        eventLog,
        lastDiagnostics,
        playTurnStatusLines,
        chronoState, setChronoState,
        sessionPrefs, setSessionPrefs,
        globalInventory,
        sessionId,
        chatMode,
        targetCharacterId,
        savedSessions,
        sessionsLoaded,
        draftBusyTurnIdx,
        latestUserPromptOverrideRef,
        submitTurn: _hookSubmitTurn,
        continueScene: _hookContinueScene,
        canContinueScene,
        loadSession: _hookLoadSession,
        performInit: _hookPerformInit,
        parkPlaySession: _hookParkPlaySession,
        newSimulation: _hookNewSimulation,
        regenerateLatestTurn,
        patchLatestTurn,
        patchTurnAt,
        selectDraftAtTurn,
        patchCharacter,
        fetchSessionsOnMount,
        renameSession: _hookRenameSession,
        deleteSession,
        exportSession,
        syncProgression,
        rewindToTurn: _hookRewindToTurn,
        deleteTurn: _hookDeleteTurn,
        branchFromTurn: _hookBranchFromTurn,
        slash,
    } = usePlay();

    const [isSimpleMode, setIsSimpleMode] = useState(() => {
        return localStorage.getItem('ET_IS_SIMPLE_MODE') === 'true';
    });

    const enterSimpleMode = () => {
        setIsSimpleMode(true);
        localStorage.setItem('ET_IS_SIMPLE_MODE', 'true');
    };

    const exitSimpleMode = () => {
        setIsSimpleMode(false);
        localStorage.setItem('ET_IS_SIMPLE_MODE', 'false');
    };
    const {
        health,
        serverUnreachable,
        bootstrapDone,
        loadHealth,
        apiStatus,
        setApiStatus,
    } = useBootstrap();
    const navigate = useNavigate();
    const location = useLocation();

    useEffect(() => {
        if (!userChar || userCharLabel) return;
        const resolved = resolveUserDisplayName(userChar, characters, '');
        if (resolved && resolved.toLowerCase() !== String(userChar).toLowerCase()) {
            setUserCharLabel(resolved);
        }
    }, [userChar, characters, userCharLabel, setUserCharLabel]);

    const [degradedHealthDismissed, setDegradedHealthDismissed] = useState(false);
    const [navActiveView, setNavActiveView] = useState('HOME');
    const [settingsTab, setSettingsTab] = useState('advanced');
    const [isForgeMenuOpen, setIsForgeMenuOpen] = useState(false);
    const [studioCreationType, setStudioCreationType] = useState(null);
    const [studioOpenTarget, setStudioOpenTarget] = useState(null);
    const [pendingWorldDeployId, setPendingWorldDeployId] = useState(null);

    const [cachedCatalog, setCachedCatalog] = useState({ worlds: [], personas: [], library_personas: [], resume: null });
    const [catalogHydrated, setCatalogHydrated] = useState(false);

    const onCatalogLoaded = useCallback((newCat) => {
        setCachedCatalog(newCat);
        setCatalogHydrated(true);
    }, []);
    const [studioCharacters, setStudioCharacters] = useState([]);
    const [studioWorlds, setStudioWorlds] = useState([]);

    const prevTurnForChapterRef = useRef(null);
    /** Blocks URL/session effects while leaving or entering play. */
    const playNavLockRef = useRef(null);
    const playBootRestoreRef = useRef(false);
    const [portraitScope, setPortraitScope] = useState('local');

    useEffect(() => {
        if (!isSetup) {
            prevTurnForChapterRef.current = null;
            return;
        }
        const span = Math.max(1, Number(sessionPrefs?.chapter_turns) || 20);
        const chapter = chapterNumberFromTurn(turnCount, span);
        const prevTurn = prevTurnForChapterRef.current;
        if (prevTurn !== null && turnCount > prevTurn) {
            const prevChapter = chapterNumberFromTurn(prevTurn, span);
            if (chapter > prevChapter) {
                const name = getChapterName(sessionPrefs?.chapter_names, chapter);
                notify(
                    name ? `Chapter ${chapter}: ${name}` : `Chapter ${chapter} begins.`,
                    'info',
                    4500,
                );
            }
        }
        prevTurnForChapterRef.current = turnCount;
    }, [turnCount, sessionPrefs?.chapter_turns, sessionPrefs?.chapter_names, isSetup, notify]);

    useEffect(() => {
        if (!bootstrapDone || serverUnreachable || !health?.has_any_backend) return;
        const w = worldName.trim().toLowerCase();
        if (!w || w.startsWith('dm_')) return;
        let cancelled = false;
        (async () => {
            try {
                const res = await fetch(`${API_BASE}/api/worlds`, { signal: AbortSignal.timeout(8000) });
                const data = await res.json().catch(() => ({}));
                const ids = new Set(
                    (Array.isArray(data.worlds) ? data.worlds : []).map((id) => String(id).trim().toLowerCase()),
                );
                if (!cancelled && ids.size > 0 && !ids.has(w)) {
                    setWorldName('');
                    setRoster([]);
                    setUserChar('');
                    notify(
                        `World "${worldName}" is no longer available. Choose another from Home or Studio.`,
                        'warning',
                        7000,
                    );
                }
            } catch {
                /* ignore: roster fetch will surface errors */
            }
        })();
        return () => {
            cancelled = true;
        };
    }, [bootstrapDone, serverUnreachable, health?.has_any_backend, worldName, notify]);

    useEffect(() => {
        try {
            if (playBackgroundDataUrl) localStorage.setItem(LS_PLAY_BG, playBackgroundDataUrl);
            else localStorage.removeItem(LS_PLAY_BG);
        } catch {
            /* quota or private mode */
        }
    }, [playBackgroundDataUrl]);

    useEffect(() => {
        try {
            localStorage.setItem('ELEPHANTTAVERN_TOKEN_ECONOMY', tokenEconomyPreset);
        } catch {
            /* ignore */
        }
    }, [tokenEconomyPreset]);

    useEffect(() => {
        if (isSetup) document.body.setAttribute('data-ui-theme', 'accuracy');
        else document.body.removeAttribute('data-ui-theme');
    }, [isSetup]);

    useEffect(() => {
        setViewMode((v) => (v === 'systems' ? 'panels' : v));
    }, []);

    useEffect(() => {
        if (playTopTab !== 'advanced') return;
        const onKey = (e) => {
            if (e.key === 'Escape') setPlayTopTab('chat');
        };
        window.addEventListener('keydown', onKey);
        return () => window.removeEventListener('keydown', onKey);
    }, [playTopTab]);

    const timelineUiCallbacks = useMemo(
        () => ({
            setNavActiveView,
            setIsSetup,
            setSessionLabel,
            setWorldName,
            setUserChar,
            setUserCharLabel,
            setWorldConfig,
            confirm: modalConfirm,
            prompt: modalPrompt,
        }),
        [setNavActiveView, setIsSetup, setSessionLabel, setWorldName, setUserChar, setUserCharLabel, setWorldConfig, modalConfirm, modalPrompt],
    );

    const handleRewindTurn = useCallback(
        async (turnNo) => {
            const result = await _hookRewindToTurn(turnNo, timelineUiCallbacks);
            if (result?.cancelled) return;
            if (!result?.ok) {
                notify(result?.error || 'Rewind failed.', 'error');
                return;
            }
            notify(`Back at turn ${turnNo}.`, 'info', 2400);
        },
        [_hookRewindToTurn, timelineUiCallbacks, notify],
    );

    const handleBranchTurn = useCallback(
        async (turnNo) => {
            const result = await _hookBranchFromTurn(turnNo, timelineUiCallbacks);
            if (result?.cancelled) return;
            if (!result?.ok) {
                notify(result?.error || 'Branch failed.', 'error');
                return;
            }
            notify('Branch opened.', 'info', 2400);
        },
        [_hookBranchFromTurn, timelineUiCallbacks, notify],
    );

    const handleCopyMessage = useCallback(
        async (text) => {
            const t = String(text ?? '').trim();
            if (!t) {
                notify('Nothing to copy.', 'warning', 2000);
                return;
            }
            try {
                await navigator.clipboard.writeText(t);
                notify('Copied.', 'info', 1800);
            } catch {
                notify('Could not copy to clipboard.', 'error');
            }
        },
        [notify],
    );

    const handleDeleteTurn = useCallback(
        async (turnNo) => {
            const result = await _hookDeleteTurn(turnNo, timelineUiCallbacks);
            if (result?.cancelled) return;
            if (!result?.ok) {
                notify(result?.error || 'Delete failed.', 'error');
                return;
            }
            notify('Turn deleted.', 'info', 2400);
        },
        [_hookDeleteTurn, timelineUiCallbacks, notify],
    );

    const handleDeleteSession = useCallback(
        async (sid) => {
            const id = String(sid || '').trim();
            if (!id) return;
            if (!savedSessions.some((s) => s.session_id === id)) return;
            const ok = await modalConfirm({
                title: 'Delete session?',
                message: 'Delete this save?',
            });
            if (!ok) return;
            const deleted = await deleteSession(id);
            if (!deleted) notify('Could not delete session.', 'error');
            else notify('Session deleted.', 'info', 2400);
        },
        [savedSessions, modalConfirm, deleteSession, notify],
    );

    const jumpToEngineTurn = useCallback((engineTurn) => {
        if (engineTurn == null) return;
        const idx = turns.findIndex((t) => (t.turn_count ?? t.turn) === engineTurn);
        if (idx < 0) return;
        const el = document.getElementById(`et-turn-${idx}`);
        el?.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
        setFlashTurnIdx(idx);
        if (flashTurnTimerRef.current) window.clearTimeout(flashTurnTimerRef.current);
        flashTurnTimerRef.current = window.setTimeout(() => setFlashTurnIdx(null), 1200);
    }, [turns]);


    const [tracks, setTracks] = useState([]);
    const [currentTrack, setCurrentTrack] = useState('');
    const [isMuted, setIsMuted] = useState(false);
    const [musicPlaybackActive, setMusicPlaybackActive] = useState(false);
    const audioRef = useRef(null);


    const scrollRef = useRef(null);
    const flashTurnTimerRef = useRef(null);
    const scrollNearBottomRef = useRef(true);
    const [flashTurnIdx, setFlashTurnIdx] = useState(null);
    const [showJumpBottom, setShowJumpBottom] = useState(false);

    const updateScrollFab = useCallback(() => {
        const el = scrollRef.current;
        if (!el) return;
        const distance = el.scrollHeight - el.scrollTop - el.clientHeight;
        scrollNearBottomRef.current = distance < 120;
        setShowJumpBottom(distance > 200);
    }, []);

    const jumpToBottom = useCallback(() => {
        const el = scrollRef.current;
        if (!el) return;
        el.scrollTo({ top: el.scrollHeight, behavior: 'smooth' });
        scrollNearBottomRef.current = true;
        setShowJumpBottom(false);
    }, []);

    useEffect(() => {
        applyPlayPreferences({ fontMode, customFont, proseSize });
    }, [fontMode, customFont, proseSize]);

    useEffect(() => {
        persistFontMode(fontMode);
    }, [fontMode]);

    useEffect(() => {
        persistProseSize(proseSize);
    }, [proseSize]);

    useEffect(() => {
        persistSmartBgm(smartBgm);
    }, [smartBgm]);

    useEffect(() => {
        persistSmartBgmAutoplay(smartBgmAutoplay);
    }, [smartBgmAutoplay]);

    useEffect(() => {
        if (customFont) persistCustomFont(customFont);
    }, [customFont]);

    useEffect(() => {
        if (!sessionId || !isSetup) return;
        fetch(`${API_BASE}/api/session/play_prefs`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ token_economy_preset: tokenEconomyPreset }),
        }).catch(() => {});
    }, [sessionId, isSetup, tokenEconomyPreset]);

    useEffect(() => {
        if (sessionId) {
            localStorage.setItem('ELEPHANTTAVERN_SESSION_ID', sessionId);
            writeResumeSessionId(sessionId);
        } else {
            writeResumeSessionId('');
        }
    }, [sessionId]);

    useEffect(() => {
        const sid = String(sessionId || '').trim();
        if (!sid) {
            setPortraitScope('local');
            return;
        }
        setPortraitScope((prev) => {
            if (prev === 'local' && sid !== 'local') {
                migrateCardPortraitScope('local', sid);
            }
            return sid;
        });
    }, [sessionId]);

    useEffect(() => {
        if (!isSetup) return;
        fetch(`${API_BASE}/api/library/tracks`)
            .then((res) => res.json())
            .then((rows) => {
                const list = Array.isArray(rows) ? rows : [];
                setTracks(list);
                const meta = {};
                list.forEach((t) => {
                    const f = String(t.file || '').trim();
                    if (f && Array.isArray(t.tags))
                        meta[f] = t.tags;
                    else if (f)
                        meta[f] = [];
                });
                setMusicMeta(meta);
                setCurrentTrack((prev) => {
                    const files = list.map((t) => String(t.file || '').trim()).filter(Boolean);
                    const p = String(prev || '').trim();
                    if (p && files.includes(p)) return p;
                    return files[0] || '';
                });
            })
            .catch(() => {
                setTracks([]);
                setMusicMeta({});
                setCurrentTrack('');
            });
    }, [isSetup]);

    useEffect(() => {
        const el = audioRef.current;
        if (!el || !currentTrack) return;
        el.loop = true;
        el.src = `${API_BASE}/api/library/tracks/file/${encodeURIComponent(
            String(currentTrack || '').replace(/[\\/]/g, ''),
        )}`;
        el.load();
    }, [currentTrack]);

    useEffect(() => {
        const el = audioRef.current;
        if (!el || !currentTrack) return;
        el.muted = isMuted;
        if (musicPlaybackActive && !isMuted) {
            el.play().catch(() => {});
        } else {
            el.pause();
        }
    }, [musicPlaybackActive, isMuted, currentTrack]);

    useEffect(() => {
        const fetchRoster = async () => {
            const w = worldName.trim().toLowerCase();
            if (!w) {
                setRoster([]);
                        setIsDemoMode(false);
                if (!isSetup) setUserChar('');
                return;
            }
            if (w.startsWith('dm_') || isSetup) {
                return;
            }
            const applyRoster = (names, demo) => {
                if (demo) setIsDemoMode(true);
                else setIsDemoMode(false);
                setRoster(names);
                if (!isSetup) {
                    if (names.length > 0) {
                        setUserChar((u) => u || names[0].toLowerCase());
                    } else {
                        setUserChar('');
                    }
                }
            };
            try {
                const res = await fetch(`${API_BASE}/api/roster?world=${encodeURIComponent(worldName)}`, {
                    signal: AbortSignal.timeout(8000),
                });
                const data = await res.json().catch(() => ({}));
                const names = Array.isArray(data.roster) ? data.roster : [];
                if (names.length > 0) {
                    applyRoster(names, false);
                    return;
                }
                applyRoster([], false);
            } catch {
                applyRoster([], false);
            }
        };
        fetchRoster();
    }, [worldName, rosterNonce, isSetup]);

    useEffect(() => {
        const el = scrollRef.current;
        if (!el) return undefined;
        el.addEventListener('scroll', updateScrollFab, { passive: true });
        updateScrollFab();
        return () => el.removeEventListener('scroll', updateScrollFab);
    }, [updateScrollFab, turns.length, isSetup]);

    useEffect(() => {
        if (!scrollRef.current) return;
        if (scrollNearBottomRef.current || loading) {
            scrollRef.current.scrollTop = scrollRef.current.scrollHeight;
            setShowJumpBottom(false);
        }
    }, [turns, loading]);

    useEffect(() => {
        if (!isSetup || loading) return undefined;
        const poll = () => {
            if (document.hidden) return;
            fetch(`${API_BASE}/api/api_status`)
                .then(res => res.json())
                .then(data => setApiStatus(data))
                .catch(() => setApiStatus({ groq: "OFFLINE", reset_time: "" }));
        };
        poll();
        const id = setInterval(poll, 10000);
        const onVisible = () => { if (!document.hidden) poll(); };
        document.addEventListener('visibilitychange', onVisible);
        return () => {
            clearInterval(id);
            document.removeEventListener('visibilitychange', onVisible);
        };
    }, [isSetup, loading]);

    const _uiSettersForInit = {
        setIsSetup, setNavActiveView, setMusicPlaybackActive,
        setWorldName, setUserChar, setUserCharLabel, setPersonaId, setSessionLabel, setWorldConfig, setInitError,
        setSessionSystems, setUseInventory,
    };
    const performInit = async (e, overrides = {}) => {
        if (overrides.play_profile) {
            setPlayProfile(overrides.play_profile);
            savePlayProfile(overrides.play_profile);
        }
        await _hookPerformInit(e, overrides, {
            worldName, userChar, setupScene, npcList, playMode,
            sessionLabel, tokenEconomyPreset, useInventory, sessionSystems, roster,
            playProfile: overrides.play_profile || playProfile,
            ..._uiSettersForInit,
        });
        setRightWingTab('vitals');
        setRightWingOpen(true);
    };

    const handleFirstRunImportComplete = async (payload) => {
        const { world, char_id, character, player_name: playerName } = payload;
        const playerLabel = String(playerName || '').trim();
        if (!playerLabel) return;
        const scn = (character?.scenario && String(character.scenario).trim()) || 'Open scene';
        const sourceWorld = String(world || 'imported').trim().toLowerCase();
        const targetKey = String(char_id || character?.name || 'character').trim().toLowerCase();
        setWorldName(sourceWorld);
        setUserChar('you');
        setSetupScene(scn);
        setNpcList([]);
        setPlayMode('api');
        setRosterNonce((n) => n + 1);
        await _hookPerformInit(null, {
            world: sourceWorld,
            user_character: 'you',
            user_character_label: playerLabel,
            scene: scn,
            characters: [],
            chat_mode: 'character_dm',
            target_character_id: targetKey,
            target_world_id: sourceWorld,
            skipRosterCheck: true,
            play_profile: PROFILE_CASUAL,
            systems: { ...DM_SYSTEMS },
        }, {
            worldName: sourceWorld,
            userChar: 'you',
            setupScene: scn,
            npcList: [],
            playMode: 'api',
            sessionLabel,
            tokenEconomyPreset,
            useInventory,
            sessionSystems: { ...DM_SYSTEMS },
            roster,
            playProfile: PROFILE_CASUAL,
            ..._uiSettersForInit,
        });
    };

    const submitTurn = useCallback(async (e) => {
        await _hookSubmitTurn(e, {
            smartBgm,
            smartBgmAutoplay,
            musicPlaybackActive,
            musicMeta,
            currentTrack,
            setCurrentTrack,
            setMusicPlaybackActive,
            setShowCommandHelp: slash.setShowCommandHelp,
            setFilteredCommands: slash.setFilteredCommands,
            setShowParamSuggestions: slash.setShowParamSuggestions,
            setParameterSuggestions: slash.setParameterSuggestions,
        });
    }, [_hookSubmitTurn, smartBgm, smartBgmAutoplay, musicPlaybackActive, musicMeta, currentTrack, slash]);

    const continueScene = useCallback(async (e) => {
        await _hookContinueScene(e, {
            smartBgm,
            smartBgmAutoplay,
            musicPlaybackActive,
            musicMeta,
            currentTrack,
            setCurrentTrack,
            setMusicPlaybackActive,
            setShowCommandHelp: slash.setShowCommandHelp,
            setFilteredCommands: slash.setFilteredCommands,
            setShowParamSuggestions: slash.setShowParamSuggestions,
            setParameterSuggestions: slash.setParameterSuggestions,
        });
    }, [_hookContinueScene, smartBgm, smartBgmAutoplay, musicPlaybackActive, musicMeta, currentTrack, slash]);

    const portraitMap = useMemo(() => {
        const m = {};
        for (const c of characters || []) {
            const raw = c?.portrait;
            if (!raw) continue;
            const url = resolvePortraitUrl(raw, API_BASE, worldName);
            if (!url) continue;
            const nm = String(c.name || '').trim().toLowerCase();
            if (nm) {
                m[nm] = url;
                const first = nm.split(/\s+/).filter(Boolean)[0];
                if (first && first.length >= 2 && first !== nm) m[first] = url;
            }
            const rid = String(c.character_id || '').trim().toLowerCase();
            if (rid) m[rid] = url;
        }
        return m;
    }, [characters, worldName]);

    const portraitUrlForSpeaker = useCallback(
        (speaker) => {
            const l = String(speaker || '').trim().toLowerCase();
            if (!l) return null;
            const fromMap = portraitMap[l];
            if (fromMap) return fromMap;
            const ch = findCharacterByName(characters, speaker);
            const raw = ch?.portrait;
            if (!raw) return null;
            const u = resolvePortraitUrl(raw, API_BASE, worldName);
            return u && String(u).trim() ? u : null;
        },
        [portraitMap, characters, worldName],
    );

    const worldPortraitUrl = worldName
        ? `${API_BASE}/api/studio/world/cover?world_id=${encodeURIComponent(String(worldName).trim())}`
        : '';

    useEffect(() => { fetchSessionsOnMount(); }, [fetchSessionsOnMount]);

    const loadSession = useCallback(async (sid) => {
        const id = String(sid || '').trim();
        if (!id) return;
        if (sessionId === id && isSetup) return;
        playNavLockRef.current = 'entering';
        await _hookLoadSession(id, {
            setIsSetup, setNavActiveView, setMusicPlaybackActive,
            setWorldName, setUserChar, setUserCharLabel, setPersonaId, setSessionLabel, setWorldConfig,
            setSessionSystems, setUseInventory,
        });
        writeResumeSessionId(id);
        setNavActiveView('CHAT');
        navigate(`/play?session=${encodeURIComponent(id)}`, { replace: true });
    }, [_hookLoadSession, navigate, setSessionSystems, setUseInventory, sessionId, isSetup]);

    const renameSession = useCallback(async (sid, label) => {
        const ok = await _hookRenameSession(sid, label);
        if (ok && sid === sessionId) setSessionLabel(String(label ?? '').trim());
        return ok;
    }, [_hookRenameSession, sessionId]);

    const parkPlaySession = useCallback(async (targetView = 'HOME') => {
        const result = await _hookParkPlaySession({
            setIsSetup, setNavActiveView, setMusicPlaybackActive, setInitError,
        }, targetView);
        if (!result?.ok) {
            notify('Could not save before leaving.', 'error');
        } else {
            setSessionLabel('');
        }
        return result;
    }, [_hookParkPlaySession, notify]);

    const newSimulation = useCallback(async (targetView = 'HOME') => {
        await _hookNewSimulation({
            setIsSetup, setNavActiveView, setMusicPlaybackActive, setInitError,
        }, targetView);
        setSessionLabel('');
    }, [_hookNewSimulation]);

    const requestNewChat = async () => {
        const ok = await modalConfirm({
            title: 'Reset session?',
            message: 'Clear this run and return to setup?',
            confirmText: 'Reset',
            type: 'danger'
        });
        if (ok) {
            newSimulation();
        }
    };

    useEffect(() => {
        if (health?.status !== 'degraded') {
            setDegradedHealthDismissed(false);
        }
    }, [health?.status]);

    const showGlobalNav = bootstrapDone && !serverUnreachable;
    const hasResumableChat = savedSessions.some((s) => Boolean(s?.session_id));
    const canOpenChat = isSetup || hasResumableChat;
    const latestResumableSessionId =
        savedSessions.find((s) => Boolean(s?.session_id))?.session_id || null;

    const viewForPath = (pathname) => {
        if (pathname.startsWith('/studio')) return 'STUDIO';
        if (pathname === '/settings') return 'SETTINGS';
        if (pathname === '/play') return 'CHAT';
        return 'HOME';
    };

    useEffect(() => {
        const m = location.pathname.match(/^\/studio\/world\/([^/]+)/);
        if (m) {
            const worldId = decodeURIComponent(m[1]);
            setStudioCreationType(null);
            setStudioOpenTarget({ type: 'world', worldId });
            setNavActiveView('STUDIO');
        }
    }, [location.pathname]);

    // Clear enter lock once play route is active.
    useEffect(() => {
        if (playNavLockRef.current === 'entering' && location.pathname === '/play') {
            playNavLockRef.current = null;
        }
    }, [location.pathname]);

    // Browser back to home while session active — park instead of trapping user in play.
    const browserBackParkRef = useRef(false);
    useEffect(() => {
        if (playNavLockRef.current) return;
        if (location.pathname !== '/' || !isSetup) {
            browserBackParkRef.current = false;
            return;
        }
        if (navActiveView !== 'HOME') return;
        if (browserBackParkRef.current) return;
        browserBackParkRef.current = true;
        playNavLockRef.current = 'leaving';
        clearResumeSessionId();
        parkPlaySession('HOME').finally(() => {
            playNavLockRef.current = null;
            browserBackParkRef.current = false;
        });
    }, [location.pathname, isSetup, navActiveView, parkPlaySession]);

    // Keep URL aligned when play is active (never pull user back from `/`).
    useEffect(() => {
        if (playNavLockRef.current === 'leaving') return;
        if (!isSetup || navActiveView !== 'CHAT') return;
        if (location.pathname === '/') return;
        const target = sessionId
            ? `/play?session=${encodeURIComponent(sessionId)}`
            : '/play';
        const expectedSearch = sessionId ? `?session=${encodeURIComponent(sessionId)}` : '';
        if (location.pathname !== '/play' || location.search !== expectedSearch) {
            playNavLockRef.current = 'entering';
            navigate(target, { replace: true });
        }
    }, [isSetup, navActiveView, sessionId, location.pathname, location.search, navigate]);

    // URL → shell view (pathname is source of truth).
    useEffect(() => {
        if (playNavLockRef.current === 'leaving') return;
        if (location.pathname === '/') {
            if (playNavLockRef.current === 'entering') return;
            setNavActiveView('HOME');
            return;
        }
        const view = viewForPath(location.pathname);
        if (view === 'CHAT' && !canOpenChat) {
            navigate('/', { replace: true });
            return;
        }
        setNavActiveView(view);
    }, [location.pathname, canOpenChat, navigate]);

    // Restore session only from `/play` URL (query param or one-time cold refresh).
    useEffect(() => {
        if (playNavLockRef.current === 'leaving') return;
        if (!sessionsLoaded || isSetup) return;
        if (location.pathname !== '/play') return;
        if (navActiveView === 'HOME') return;

        const q = new URLSearchParams(location.search);
        const sidFromUrl = q.get('session');
        if (sidFromUrl) {
            if (sessionId === sidFromUrl && isSetup) return;
            loadSession(sidFromUrl);
            return;
        }

        if (playBootRestoreRef.current) return;
        playBootRestoreRef.current = true;
        const stored = readResumeSessionId();
        if (!stored) return;
        playNavLockRef.current = 'entering';
        navigate(`/play?session=${encodeURIComponent(stored)}`, { replace: true });
        loadSession(stored);
    }, [sessionsLoaded, isSetup, navActiveView, sessionId, location.pathname, location.search, loadSession, navigate]);

    const navigateView = async (view) => {
        setIsForgeMenuOpen(false);
        if (view === 'HOME') {
            setStudioOpenTarget(null);
            playNavLockRef.current = 'leaving';
            clearResumeSessionId();
            setNavActiveView('HOME');
            navigate('/', { replace: true });
            try {
                if (isSetup) {
                    await parkPlaySession('HOME');
                }
            } finally {
                playNavLockRef.current = null;
            }
            return;
        }
        if (view === 'CHAT') {
            if (!canOpenChat) return;
            playNavLockRef.current = 'entering';
            setNavActiveView('CHAT');
            if (!isSetup && latestResumableSessionId) {
                await loadSession(latestResumableSessionId);
                return;
            }
            const target = sessionId
                ? `/play?session=${encodeURIComponent(sessionId)}`
                : '/play';
            navigate(target);
            return;
        }
        if (view === 'STUDIO') {
            setStudioCreationType(null);
            setStudioOpenTarget(null);
            setNavActiveView('STUDIO');
            navigate('/studio');
            return;
        }
        if (view === 'SETTINGS') {
            setNavActiveView('SETTINGS');
            navigate('/settings');
        }
    };

    const forgePick = (creationType) => {
        setIsForgeMenuOpen(false);
        setStudioOpenTarget(null);
        setStudioCreationType(creationType);
        setNavActiveView('STUDIO');
        navigate('/studio');
    };

    const openStudioFromHome = useCallback((target) => {
        setIsForgeMenuOpen(false);
        setStudioCreationType(null);
        setStudioOpenTarget(target);
        setNavActiveView('STUDIO');
        const worldId = target?.worldId || target?.world_id;
        if (worldId) {
            navigate(`/studio/world/${encodeURIComponent(String(worldId).trim())}`);
        } else {
            navigate('/studio');
        }
    }, [navigate]);

    const playWorldFromStudio = useCallback(async (worldId) => {
        setNavActiveView('HOME');
        const wid = String(worldId || '').trim().toLowerCase();
        const w = (cachedCatalog.worlds || []).find((x) => String(x.id || '').toLowerCase() === wid);
        if (!w) {
            notify('World not found on shelf.', 'error');
            return;
        }
        const overrides = buildQuickDeployOverrides({
            world: w,
            catalog: cachedCatalog,
            savedSessions,
        });
        if (!overrides) {
            setPendingWorldDeployId(wid);
            return;
        }
        persistQuickDeployPrefs(w, overrides);
        await performInit(null, overrides);
    }, [cachedCatalog, savedSessions, notify, performInit]);

    const toggleForgeMenu = (forced) => {
        if (typeof forced === 'boolean') {
            setIsForgeMenuOpen(forced);
        } else {
            setIsForgeMenuOpen((o) => !o);
        }
    };

    const shellAmbient =
        navActiveView === 'STUDIO' ? 'studio' : navActiveView === 'SETTINGS' ? 'settings' : 'home';

    if (isSimpleMode) {
        return <SimpleModeApp onExitSimpleMode={exitSimpleMode} />;
    }

    if (!isSetup) {
        if (!bootstrapDone && !serverUnreachable) {
                                return (
                <div className="app-shell app-shell--setup" data-ambient="home">
                    <div className="et-bootstrap-loading">Connecting…</div>
                        </div>
            );
        }
        if (serverUnreachable) {
            return (
                <div className="app-shell app-shell--setup et-server-down" data-ambient="home">
                    <div className="setup-card et-server-down__panel">
                        <h1 className="setup-screen-title">Backend isn&apos;t running</h1>
                        <p>
                            Start the backend from the project folder, then retry. In a terminal at{' '}
                            <code className="et-backend-gate__code">ElephantTavern</code>, run:{' '}
                            <code className="et-backend-gate__code">npm start</code>
                        </p>
                        <PrimaryButton type="button" className="setup-btn" onClick={() => loadHealth()}>
                            Retry
                        </PrimaryButton>
                        <GhostButton type="button" className="setup-btn" style={{marginTop: '1rem', backgroundColor: '#334155', color: '#cbd5e1'}} onClick={enterSimpleMode}>
                            Play in Simple Mode (Serverless)
                        </GhostButton>
                    </div>
                                        </div>
            );
        }
        const homeScreen = (
            <HomeScreen
                apiBase={API_BASE}
                savedSessions={savedSessions}
                loadSession={loadSession}
                launchFromHome={(overrides) => performInit(null, overrides)}
                setWorldName={setWorldName}
                setRosterNonce={setRosterNonce}
                isDemoMode={isDemoMode}
                degradedHealthMessage={
                    (health?.status === 'degraded' || health?.status === 'no_backend') && !degradedHealthDismissed
                        ? health.message
                        : null
                }
                onDismissDegradedHealth={() => setDegradedHealthDismissed(true)}
                onConfigureKeys={() => {
                    setSettingsTab('models');
                    navigateView('SETTINGS');
                }}
                initError={initError}
                onDismissInitError={() => setInitError('')}
                loading={loading}
                deleteSession={deleteSession}
                exportSession={exportSession}
                renameSession={renameSession}
                onStudioOpenWorld={(worldId) => openStudioFromHome({ type: 'world', worldId })}
                onStudioOpenCharacter={(worldId, charId) =>
                    openStudioFromHome({ type: 'character', worldId, charId })
                }
                onStudioOpenPersonaInstance={(worldId, charId) =>
                    openStudioFromHome({ type: 'persona_instance', worldId, charId })
                }
                onStudioOpenSection={(section) => openStudioFromHome({ type: 'section', section })}
                onStudioForgeWorld={() => forgePick('world')}
                onStudioForgeCharacter={() => forgePick('character')}
                onStudioForgePersona={() => forgePick('persona')}
                onStudioImportCharacter={(worldId) =>
                    openStudioFromHome({ type: 'import_character', worldId })
                }
                onQuickStartComplete={handleFirstRunImportComplete}
                initialCatalog={cachedCatalog}
                initialHydrated={catalogHydrated}
                onCatalogLoaded={onCatalogLoaded}
                pendingWorldDeployId={pendingWorldDeployId}
                onPendingWorldDeployHandled={() => setPendingWorldDeployId(null)}
            />
        );

        const setupBody =
            navActiveView === 'CHAT' ? (
                <ChatGateView onGoHome={() => navigateView('HOME')} />
            ) : navActiveView === 'STUDIO' ? (
                <Studio
                    apiBase={API_BASE}
                    forgeIntent={studioCreationType}
                    onClearForgeIntent={() => setStudioCreationType(null)}
                    openTarget={studioOpenTarget}
                    onClearOpenTarget={() => setStudioOpenTarget(null)}
                    initialCharacters={studioCharacters}
                    initialWorlds={studioWorlds}
                    onListsLoaded={(chars, worlds) => {
                        setStudioCharacters(chars);
                        setStudioWorlds(worlds);
                    }}
                    catalog={cachedCatalog}
                    savedSessions={savedSessions}
                    onLaunchInit={(overrides) => performInit(null, overrides)}
                    onCreatePersona={() => forgePick('persona')}
                    onPlayWorld={playWorldFromStudio}
                />
            ) : navActiveView === 'SETTINGS' ? (
                <SettingsView
                    apiBase={API_BASE}
                    tokenEconomyPreset={tokenEconomyPreset}
                    setTokenEconomyPreset={setTokenEconomyPreset}
                    smartBgm={smartBgm}
                    setSmartBgm={setSmartBgm}
                    smartBgmAutoplay={smartBgmAutoplay}
                    setSmartBgmAutoplay={setSmartBgmAutoplay}
                    fontMode={fontMode}
                    setFontMode={setFontMode}
                    customFont={customFont}
                    setCustomFont={setCustomFont}
                    proseSize={proseSize}
                    setProseSize={setProseSize}
                    directStatEdit={directStatEdit}
                    setDirectStatEdit={setDirectStatEdit}
                    activeTab={settingsTab}
                    onTabChange={setSettingsTab}
                />
            ) : (
                homeScreen
            );

        return (
            <div
                className={`app-shell app-shell--setup ${showGlobalNav ? 'et-has-global-nav' : ''}`}
                data-ambient={shellAmbient}
            >
                {showGlobalNav ? (
                    <GlobalNavbar
                        activeView={navActiveView}
                        onNavigate={navigateView}
                        isForgeMenuOpen={isForgeMenuOpen}
                        onForgeMenuToggle={toggleForgeMenu}
                        onForgePick={forgePick}
                        canOpenChat={canOpenChat}
                    />
                ) : null}
                <div
                    className="et-nav-screen screen-enter"
                >
                    {setupBody}
                </div>
        </div>
    );
    }

    return (
        <div
            className={`app-shell app-shell--play ${showGlobalNav ? 'et-has-global-nav' : ''}`}
            data-ambient={shellAmbient}
            data-rp-open={rightWingOpen ? 'true' : 'false'}
            data-view-mode={viewMode}
            data-play-bg={playBackgroundDataUrl ? 'true' : 'false'}
        >
            {/* Ambient image only on chat; Studio/Settings use their own surfaces */}
            {playBackgroundDataUrl &&
            navActiveView !== 'STUDIO' &&
            navActiveView !== 'SETTINGS' ? (
                <div
                    className="play-ambient-bg"
                    style={{ backgroundImage: `url(${playBackgroundDataUrl})` }}
                    aria-hidden
                />
            ) : null}
            {showGlobalNav ? (
                <GlobalNavbar
                    activeView={navActiveView}
                    onNavigate={navigateView}
                    isForgeMenuOpen={isForgeMenuOpen}
                    onForgeMenuToggle={toggleForgeMenu}
                    onForgePick={forgePick}
                    canOpenChat={canOpenChat}
                />
            ) : null}
            <audio ref={audioRef} loop />
            {navActiveView === 'STUDIO' ? (
                <div key="play-studio" className="et-play-nav-fill et-nav-screen screen-enter">
                    <Studio
                        apiBase={API_BASE}
                        forgeIntent={studioCreationType}
                        onClearForgeIntent={() => setStudioCreationType(null)}
                        openTarget={studioOpenTarget}
                        onClearOpenTarget={() => setStudioOpenTarget(null)}
                        preferredWorldId={worldName || null}
                        initialCharacters={studioCharacters}
                        initialWorlds={studioWorlds}
                        onListsLoaded={(chars, worlds) => {
                            setStudioCharacters(chars);
                            setStudioWorlds(worlds);
                        }}
                        catalog={cachedCatalog}
                        savedSessions={savedSessions}
                        onLaunchInit={(overrides) => performInit(null, overrides)}
                        onCreatePersona={() => forgePick('persona')}
                        onPlayWorld={playWorldFromStudio}
                    />
                </div>
            ) : navActiveView === 'SETTINGS' ? (
                <div key="play-settings" className="et-play-nav-fill et-nav-screen screen-enter">
                    <SettingsView
                        apiBase={API_BASE}
                        diagnostics={lastDiagnostics}
                        turns={turns}
                        eventLog={eventLog}
                        loading={loading}
                        scene={scene}
                        apiStatus={apiStatus}
                        sessionId={sessionId}
                        onExport={() => exportSession()}
                        onSyncProgression={syncProgression}
                        onNewSimulation={newSimulation}
                        tokenEconomyPreset={tokenEconomyPreset}
                        setTokenEconomyPreset={setTokenEconomyPreset}
                        smartBgm={smartBgm}
                        setSmartBgm={setSmartBgm}
                        smartBgmAutoplay={smartBgmAutoplay}
                        setSmartBgmAutoplay={setSmartBgmAutoplay}
                        fontMode={fontMode}
                        setFontMode={setFontMode}
                        customFont={customFont}
                        setCustomFont={setCustomFont}
                        proseSize={proseSize}
                        setProseSize={setProseSize}
                        sessionActive={Boolean(sessionId && isSetup)}
                        playMode={playMode}
                        directStatEdit={directStatEdit}
                        setDirectStatEdit={setDirectStatEdit}
                        worldName={worldName}
                        chronoState={chronoState}
                        globalInventory={globalInventory}
                        activeTab={settingsTab}
                        onTabChange={setSettingsTab}
                    />
                </div>
            ) : (
            <div className="play-chrome">
                <div className="play-tab-strip glass specular-edge" role="tablist" aria-label="Play screens">
                </div>

                <div className="play-chrome-body">
                    <div
                        className="play-panel play-panel--chat"
                        role="tabpanel"
                        id="play-panel-chat"
                        aria-labelledby="play-tab-chat"
                        hidden={playTopTab !== 'chat'}
                    >
                        <PlayChatChrome
                            worldName={worldName}
                            worldConfig={worldConfig}
                characters={characters}
                scene={scene}
                            userChar={userChar}
                            userCharLabel={userCharLabel}
                            personaId={personaId}
                            chatMode={chatMode}
                            targetCharacterId={targetCharacterId}
                            turnCount={turnCount}
                            patchCharacter={patchCharacter}
                            directStatEdit={directStatEdit}
                            fontMode={fontMode}
                            setFontMode={setFontMode}
                            viewMode={viewMode}
                            setViewMode={setViewMode}
                isMuted={isMuted}
                setIsMuted={setIsMuted}
                tracks={tracks}
                currentTrack={currentTrack}
                setCurrentTrack={setCurrentTrack}
                musicPlaybackActive={musicPlaybackActive}
                setMusicPlaybackActive={setMusicPlaybackActive}
                isDemoMode={isDemoMode}
                            turnLog={turnLog}
                            eventLog={eventLog}
                            worldState={worldState}
                            turns={turns}
                sessionId={sessionId}
                            sessionLabel={sessionLabel}
                            onMemoryHoverEngineTurn={jumpToEngineTurn}
                            savedSessions={savedSessions}
                            loadSession={loadSession}
                            deleteSession={handleDeleteSession}
                            chronoState={chronoState}
                            sessionPrefs={sessionPrefs}
                            onSceneChange={setScene}
                            onChronoChange={setChronoState}
                            onSessionPrefsChange={setSessionPrefs}
                            playMode={playMode}
                            tokenEconomyPreset={tokenEconomyPreset}
                            setTokenEconomyPreset={setTokenEconomyPreset}
                            setPlayTopTab={setPlayTopTab}
                            diagnostics={lastDiagnostics}
                            leftWingOpen={leftWingOpen}
                            leftWingTab={leftWingTab}
                            setLeftWingOpen={setLeftWingOpen}
                            setLeftWingTab={setLeftWingTab}
                            rightWingOpen={rightWingOpen}
                            rightWingTab={rightWingTab}
                            setRightWingOpen={setRightWingOpen}
                            setRightWingTab={setRightWingTab}
                            onNewChat={requestNewChat}
                            onOpenModelSettings={() => {
                                setSettingsTab('models');
                                setNavActiveView('SETTINGS');
                            }}
                            playBackgroundDataUrl={playBackgroundDataUrl}
                            setPlayBackgroundDataUrl={setPlayBackgroundDataUrl}
                            narrative={
                                <div className="play-main-column">
                                    <div ref={scrollRef} className="scroll-host">
                                        {turns.length === 0 && !loading && (
                                            <div className="play-empty-wrap">
                                                <p className="empty empty--play">Say something to begin.</p>
                                            </div>
                                        )}
                                        {turns.length === 0 && loading && (
                                            <div className="play-empty-wrap">
                                                <PlayChatSpinner />
                                            </div>
                                        )}
                                        <PlayTurnList
                                            turns={turns}
                                            viewMode={viewMode}
                                            loading={loading}
                                            draftBusyTurnIdx={draftBusyTurnIdx}
                                            flashTurnIdx={flashTurnIdx}
                                            scene={scene}
                                            sessionPrefs={sessionPrefs}
                                            startChapter={startChapter}
                                            characters={characters}
                                            userChar={userChar}
                                            userCharLabel={userCharLabel}
                                            portraitMap={portraitMap}
                                            portraitUrlForSpeaker={portraitUrlForSpeaker}
                                            worldPortraitUrl={worldPortraitUrl}
                                            worldName={worldName}
                                            chatMode={chatMode}
                                            sessionId={sessionId}
                                            portraitScope={portraitScope}
                                            targetCharacterId={targetCharacterId}
                                            personaId={personaId}
                                            latestUserPromptOverrideRef={latestUserPromptOverrideRef}
                                            regenerateLatestTurn={regenerateLatestTurn}
                                            selectDraftAtTurn={selectDraftAtTurn}
                                            continueScene={continueScene}
                                            canContinueScene={canContinueScene}
                                            patchLatestTurn={patchLatestTurn}
                                            patchTurnAt={patchTurnAt}
                                            onRewindTurn={handleRewindTurn}
                                            onBranchTurn={handleBranchTurn}
                                            onCopyMessage={handleCopyMessage}
                                            onDeleteTurn={handleDeleteTurn}
                                        />
                </div>
                <JumpToBottomFab visible={showJumpBottom} onClick={jumpToBottom} />
                <PlayInputZone
                    input={input}
                    loading={loading}
                    playTurnStatusLines={playTurnStatusLines}
                    slash={slash}
                    onSubmit={submitTurn}
                />
            </div>
                            }
                        />
            </div>

                    <div
                        className="play-panel play-panel--advanced"
                        role="tabpanel"
                        id="play-panel-advanced"
                        aria-labelledby="play-tab-advanced"
                        hidden={playTopTab !== 'advanced'}
                    >
                        <AdvancedPanel
                            tokenEconomyPreset={tokenEconomyPreset}
                            setTokenEconomyPreset={setTokenEconomyPreset}
                            smartBgm={smartBgm}
                            setSmartBgm={setSmartBgm}
                            smartBgmAutoplay={smartBgmAutoplay}
                            setSmartBgmAutoplay={setSmartBgmAutoplay}
                            fontMode={fontMode}
                            setFontMode={setFontMode}
                            customFont={customFont}
                            setCustomFont={setCustomFont}
                            proseSize={proseSize}
                            setProseSize={setProseSize}
                            sessionActive={Boolean(sessionId && isSetup)}
                            directStatEdit={directStatEdit}
                            setDirectStatEdit={setDirectStatEdit}
                        />
                    </div>
                </div>
            </div>
            )}
        </div>
    );
}

export default function App() {
    return (
        <BootstrapProvider>
            <BrowserRouter>
                <SessionProvider>
                    <AppPlayShell>
                        <AppContent />
                    </AppPlayShell>
                </SessionProvider>
            </BrowserRouter>
        </BootstrapProvider>
    );
}
