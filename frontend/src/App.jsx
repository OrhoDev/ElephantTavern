import { useState, useEffect, useLayoutEffect, useRef, useCallback, useMemo } from 'react';
import { BrowserRouter, useLocation, useNavigate } from 'react-router-dom';
import { BootstrapProvider, useBootstrap } from './context/BootstrapProvider';
import { usePlaySession, playSlashUiRef } from './context/PlayProvider';
import { SessionProvider, useSession } from './context/SessionProvider';
import { usePlayPreferences } from './context/PlayPreferencesProvider';
import AppPlayShell from './components/AppPlayShell';
import { writeResumeSessionId, readResumeSessionId, clearResumeSessionId } from './routes/sessionResume';
import PlayChatChrome from './components/play/PlayChatChrome';
import PlayTurnList from './components/play/PlayTurnList';
import { resolveUserDisplayName } from './utils/userDisplayName';
import HomeScreen from './home/HomeScreen';
import PlayChatSpinner from './components/play/PlayChatSpinner';
import AdvancedPanel from './components/play/AdvancedPanel';
import { resolvePortraitUrl, withChatAvatarSize, buildWorldCoverChatUrl } from './utils/portraitUrl';
import { globalAnalystPendingStrip } from './utils/analystPending';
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
import ProductTour from './onboarding/ProductTour';
import SetupSheet from './onboarding/SetupSheet';
import { pickTalkStarters } from './onboarding/talkStarters';
import { buildQuickTalkOverrides } from './utils/playLaunch';
import {
    CHAT_GUIDE_STEPS,
    HOME_GUIDE_STEPS,
    MODELS_GUIDE_STEPS,
    STUDIO_GUIDE_STEPS,
    clearChatTourDone,
    clearTourDone,
    isChatTourDone,
    isTourDone,
} from './onboarding/tourSteps';
import { ChatGateView, SettingsView } from './views/NavViews';
import Studio from './studio/Studio';
import StudioGuidePanel from './studio/guide/StudioGuidePanel';
import PrimaryButton from './components/ui/PrimaryButton';
import EtInlineSpinner from './components/ui/EtInlineSpinner';
import { Icons } from './components/ui/Icons';
import { findCharacterByName } from './components/CharacterHoverTip';
import PairClaimGate from './components/PairClaimGate';
import { useNotifications } from './context/NotificationContext';
import PlayInputDock from './components/play/PlayInputDock';
import { findTranscriptHits } from './utils/transcriptFind';
import ApiStatusPoller from './components/play/ApiStatusPoller';
import JumpToBottomFab from './components/play/JumpToBottomFab';
import { API_BASE } from './utils/apiBase';
import { isHostBrowser } from './utils/pairToken';
import { isPlayNarrow } from './utils/playNarrow';
import { useVisualViewportInsets } from './hooks/useVisualViewportInsets';
import { buildQuickDeployOverrides, persistQuickDeployPrefs } from './utils/playLaunch';
import { PROFILE_ADAPTIVE, savePlayProfile } from './utils/playProfile';
import { setBootSplashVisible, settleWithTimeout } from './utils/bootSplash';
import { autoLoadRegisteredStExtensions } from './home/StExtensionTry';
import { ST_EXTENSION_HOST_ENABLED } from './utils/stExtensionHost';

const LS_PLAY_BG = 'ET_PLAY_BG_DATAURL';
const LS_ET_WORLD_SELECTED = 'ET_WORLD_SELECTED';



function AppContent() {
    useVisualViewportInsets();
    const { notify, confirm: modalConfirm, prompt: modalPrompt } = useNotifications();
    const {
        roster, setRoster,
        isSetup, setIsSetup,
        worldConfig, setWorldConfig,
        worldName, setWorldName,
        userChar, setUserChar,
        userCharLabel, setUserCharLabel,
        personaId, setPersonaId,
        npcList,
        startChapter,
        sessionLabel, setSessionLabel,
        rosterNonce, setRosterNonce,
        setupScene,
        playMode,
        useInventory, setUseInventory,
        setPlayProfile,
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
        proseColors,
        proseMarkers,
        viewMode, setViewMode,
        playBackgroundDataUrl, setPlayBackgroundDataUrl,
    } = usePlayPreferences();

    const {
        turns,
        characters,
        scene, setScene,
        sceneDisplay,
        setSceneDisplay,
        setSceneAndMirrorDraft,
        setChronoAndMirrorDraft,
        loading,
        generating,
        suggesting,
        analystPending,
        turnCount,
        worldState,
        pinnedMessages,
        toggleMessagePin,
        styleFeedbackByTurn,
        rateNarrationStyle,
        turnLog,
        turnPagination,
        loadingOlderTurns,
        fetchOlderTurns,
        eventLog,
        lastDiagnostics,
        playTurnProof,
        playRailHints,
        chronoState, setChronoState,
        sessionPrefs, setSessionPrefs,
        globalInventory: _globalInventory,
        sessionId,
        chatMode,
        targetCharacterId,
        savedSessions,
        sessionsLoaded,
        draftBusyTurnIdx,
        latestUserPromptOverrideRef,
        submitTurn: _hookSubmitTurn,
        stopTurn,
        suggestReply,
        stopSuggest,
        continueScene: _hookContinueScene,
        canContinueScene,
        loadSession: _hookLoadSession,
        performInit: _hookPerformInit,
        parkPlaySession: _hookParkPlaySession,
        regenerateLatestTurn,
        patchLatestTurn,
        patchTurnAt,
        selectDraftAtTurn,
        patchCharacter,
        godEdit,
        refreshLiveHudAfterRevert,
        fetchSessionsOnMount,
        refetchSessions,
        renameSession: _hookRenameSession,
        deleteSession,
        exportSession,
        rewindToTurn: _hookRewindToTurn,
        deleteTurn: _hookDeleteTurn,
        branchFromTurn: _hookBranchFromTurn,
    } = usePlaySession();

    const {
        health,
        serverUnreachable,
        bootstrapDone,
        loadHealth,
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

    const [navActiveView, setNavActiveView] = useState('HOME');
    /** @type {[{ steps: object[], persist: boolean | 'product' | 'chat' } | null, function]} */
    const [tourPack, setTourPack] = useState(null);
    const [setupOpen, setSetupOpen] = useState(false);
    /** @type {[null | 'card' | 'chat' | 'st', function]} */
    const [pendingImportTab, setPendingImportTab] = useState(null);
    const [talkAfterCardImport, setTalkAfterCardImport] = useState(false);
    const [studioGuideOpen, setStudioGuideOpen] = useState(false);
    const [isImportMenuOpen, setIsImportMenuOpen] = useState(false);
    const [studioCreationType, setStudioCreationType] = useState(null);
    const [studioOpenTarget, setStudioOpenTarget] = useState(null);
    const [pendingWorldDeployId, setPendingWorldDeployId] = useState(null);

    const [cachedCatalog, setCachedCatalog] = useState({ worlds: [], personas: [], library_personas: [], resume: null });
    const talkCharacters = useMemo(() => pickTalkStarters(cachedCatalog), [cachedCatalog]);
    const [catalogHydrated, setCatalogHydrated] = useState(false);
    /** Boot splash gate — true after the first catalog attempt finishes (ok or fail). */
    const [catalogBootSettled, setCatalogBootSettled] = useState(false);
    const [bootGiveUp, setBootGiveUp] = useState(false);

    useEffect(() => {
        const t = window.setTimeout(() => setBootGiveUp(true), 20000);
        return () => window.clearTimeout(t);
    }, []);

    const onCatalogLoaded = useCallback((newCat) => {
        setCachedCatalog(newCat);
        setCatalogHydrated(true);
    }, []);

    useEffect(() => {
        if (!catalogHydrated || !sessionsLoaded || isTourDone() || setupOpen || tourPack) return;
        if (!isHostBrowser()) return;
        setSetupOpen(true);
    }, [catalogHydrated, sessionsLoaded, setupOpen, tourPack]);

    useEffect(() => {
        if (!catalogHydrated || !sessionsLoaded || !isTourDone() || isChatTourDone() || tourPack) return;
        if (navActiveView !== 'CHAT' || !isSetup || !sessionId) return;
        setTourPack({ steps: CHAT_GUIDE_STEPS, persist: 'chat' });
    }, [catalogHydrated, sessionsLoaded, tourPack, navActiveView, isSetup, sessionId]);

    const [studioCharacters, setStudioCharacters] = useState([]);
    const [studioWorlds, setStudioWorlds] = useState([]);

    const prevTurnForChapterRef = useRef(null);
    /** Blocks URL/session effects while leaving or entering play. */
    const playNavLockRef = useRef(null);
    const playBootRestoreRef = useRef(false);
    const [portraitScope, setPortraitScope] = useState('local');

    const analystStripPending = useMemo(
        () => globalAnalystPendingStrip({
            analystPending,
            loading,
            lockTime: Boolean(sessionPrefs?.lock_time),
            lockLocation: Boolean(sessionPrefs?.lock_location),
        }),
        [analystPending, loading, sessionPrefs?.lock_time, sessionPrefs?.lock_location],
    );

    useEffect(() => {
        if (!bootstrapDone || serverUnreachable || !health?.has_any_backend) return;
        const w = worldName.trim().toLowerCase();
        if (!w || w.startsWith('dm_') || w === 'unknown') return;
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
            if (deleted) notify('Session deleted.', 'info', 2400);
        },
        [savedSessions, modalConfirm, deleteSession, notify],
    );

    const jumpToEngineTurn = useCallback((engineTurn) => {
        if (engineTurn == null) return;
        const idx = turns.findIndex((t) => (t.turn_count ?? t.turn) === engineTurn);
        if (idx < 0) return;
        turnListRef.current?.scrollToTurnIndex(idx, 'smooth');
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
    const turnListRef = useRef(null);
    const [findOpen, setFindOpen] = useState(false);
    const [findQuery, setFindQuery] = useState('');
    const [findCursor, setFindCursor] = useState(0);
    const findHits = useMemo(
        () => findTranscriptHits(turns, findOpen ? findQuery : '', {
            userName: userCharLabel || userChar,
            markers: proseMarkers,
            characters,
        }),
        [turns, findOpen, findQuery, userCharLabel, userChar, proseMarkers, characters],
    );
    useEffect(() => {
        setFindCursor(0);
    }, [findQuery]);
    const findCursorSafe = findHits.length ? Math.min(findCursor, findHits.length - 1) : 0;
    const stepFind = useCallback((delta) => {
        setFindCursor((cursor) => {
            const count = findHits.length;
            if (!count) return 0;
            const current = Math.min(cursor, count - 1);
            return (current + delta + count) % count;
        });
    }, [findHits.length]);
    const openFind = useCallback(() => setFindOpen(true), []);
    const closeFind = useCallback(() => {
        setFindOpen(false);
        setFindQuery('');
        setFindCursor(0);
    }, []);
    const scrollHostEpochRef = useRef(0);
    const [scrollHostEpoch, setScrollHostEpoch] = useState(0);
    const flashTurnTimerRef = useRef(null);
    const scrollNearBottomRef = useRef(true);
    const [flashTurnIdx, setFlashTurnIdx] = useState(null);
    const [showJumpBottom, setShowJumpBottom] = useState(false);

    const setScrollHostRef = useCallback((node) => {
        scrollRef.current = node;
        if (node) {
            scrollHostEpochRef.current += 1;
            setScrollHostEpoch(scrollHostEpochRef.current);
            scrollNearBottomRef.current = true;
        }
    }, []);

    const updateScrollFab = useCallback(() => {
        const el = scrollRef.current;
        if (!el) return;
        const distance = el.scrollHeight - el.scrollTop - el.clientHeight;
        scrollNearBottomRef.current = distance < 120;
        setShowJumpBottom(distance > 200);
    }, []);

    const jumpToBottom = useCallback(() => {
        turnListRef.current?.scrollToBottom('smooth');
        scrollNearBottomRef.current = true;
        setShowJumpBottom(false);
    }, []);

    const handleTurnListAtBottom = useCallback((atBottom) => {
        scrollNearBottomRef.current = atBottom;
        if (atBottom) setShowJumpBottom(false);
    }, []);

    useEffect(() => {
        applyPlayPreferences({ fontMode, customFont, proseSize, proseColors });
    }, [fontMode, customFont, proseSize, proseColors]);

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
            if (w.startsWith('dm_')) {
                return;
            }
            const applyRoster = (names, demo) => {
                if (demo) setIsDemoMode(true);
                else setIsDemoMode(false);
                setRoster(names);
                // Only auto-pick a default PC on the home/setup path, not mid-play.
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

    // Pin to latest message when opening/loading a chat, or when the scroll host remounts
    // (e.g. leaving Settings and returning to Chat) — not only when the session id changes.
    const lastPinnedSessionRef = useRef(null);
    const lastPinnedEpochRef = useRef(0);
    const prevTurnsLenForPinRef = useRef(0);
    useLayoutEffect(() => {
        if (!isSetup || navActiveView !== 'CHAT') return undefined;

        const sessionChanged = sessionId && sessionId !== lastPinnedSessionRef.current;
        const hostRemounted = scrollHostEpoch > 0 && scrollHostEpoch !== lastPinnedEpochRef.current;
        const turnCountIncreased = turns.length > prevTurnsLenForPinRef.current;
        prevTurnsLenForPinRef.current = turns.length;

        if (sessionChanged) {
            lastPinnedSessionRef.current = sessionId;
            scrollNearBottomRef.current = true;
        }
        if (hostRemounted) {
            lastPinnedEpochRef.current = scrollHostEpoch;
            scrollNearBottomRef.current = true;
        }

        const shouldPin =
            sessionChanged
            || hostRemounted
            || (scrollNearBottomRef.current && turnCountIncreased);

        if (!shouldPin) {
            return undefined;
        }

        const pin = () => {
            turnListRef.current?.scrollToBottom('auto');
            setShowJumpBottom(false);
        };
        pin();
        const raf = requestAnimationFrame(pin);
        return () => cancelAnimationFrame(raf);
    }, [turns.length, isSetup, sessionId, navActiveView, scrollHostEpoch]);

    const _uiSettersForInit = {
        setIsSetup, setNavActiveView, setMusicPlaybackActive,
        setWorldName, setUserChar, setUserCharLabel, setPersonaId, setSessionLabel, setWorldConfig, setInitError,
        setSessionSystems, setUseInventory,
    };
    const performInit = async (e, overrides = {}) => {
        setPlayProfile(PROFILE_ADAPTIVE);
        savePlayProfile(PROFILE_ADAPTIVE);
        const started = await _hookPerformInit(e, { ...overrides, play_profile: PROFILE_ADAPTIVE }, {
            worldName, userChar, setupScene, npcList, playMode,
            sessionLabel, useInventory, sessionSystems, roster,
            playProfile: PROFILE_ADAPTIVE,
            ..._uiSettersForInit,
        });
        // Desktop opens You so vitals are in reach; a phone that sheet covering the
        // transcript is the opposite of starting a chat.
        if (started === true) {
            if (isPlayNarrow()) {
                setLeftWingOpen(false);
                setRightWingOpen(false);
            } else {
                setRightWingTab('vitals');
                setRightWingOpen(true);
            }
        }
        return started;
    };

    const submitTurn = useCallback(async (e) => {
        const slashUi = playSlashUiRef.current;
        await _hookSubmitTurn(e, {
            smartBgm,
            smartBgmAutoplay,
            musicPlaybackActive,
            musicMeta,
            currentTrack,
            setCurrentTrack,
            setMusicPlaybackActive,
            setShowCommandHelp: slashUi?.setShowCommandHelp,
            setFilteredCommands: slashUi?.setFilteredCommands,
            setShowParamSuggestions: slashUi?.setShowParamSuggestions,
            setParameterSuggestions: slashUi?.setParameterSuggestions,
        });
    }, [_hookSubmitTurn, smartBgm, smartBgmAutoplay, musicPlaybackActive, musicMeta, currentTrack]);

    const continueScene = useCallback(async (e) => {
        const slashUi = playSlashUiRef.current;
        await _hookContinueScene(e, {
            smartBgm,
            smartBgmAutoplay,
            musicPlaybackActive,
            musicMeta,
            currentTrack,
            setCurrentTrack,
            setMusicPlaybackActive,
            setShowCommandHelp: slashUi?.setShowCommandHelp,
            setFilteredCommands: slashUi?.setFilteredCommands,
            setShowParamSuggestions: slashUi?.setShowParamSuggestions,
            setParameterSuggestions: slashUi?.setParameterSuggestions,
        });
    }, [_hookContinueScene, smartBgm, smartBgmAutoplay, musicPlaybackActive, musicMeta, currentTrack]);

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
            return u && String(u).trim() ? withChatAvatarSize(u) : null;
        },
        [portraitMap, characters, worldName],
    );

    const worldPortraitUrl = useMemo(
        () => buildWorldCoverChatUrl(API_BASE, worldName),
        [worldName],
    );

    useEffect(() => {
        if (!bootstrapDone || serverUnreachable) return;
        fetchSessionsOnMount();
    }, [bootstrapDone, serverUnreachable, fetchSessionsOnMount]);

    useEffect(() => {
        if (!bootstrapDone || serverUnreachable || catalogBootSettled) return;
        let cancelled = false;
        (async () => {
            // Spooling returns null until catalogBootSettled. On failure leave
            // catalogHydrated false so HomeScreen can mount and retry fetchCatalog.
            try {
                const r = await settleWithTimeout(
                    fetch(`${API_BASE}/api/home/catalog`, {
                        signal: AbortSignal.timeout(15000),
                    }),
                    15000,
                    'catalog timeout',
                );
                if (cancelled) return;
                if (!r.ok) return;
                const d = await r.json();
                if (cancelled) return;
                onCatalogLoaded({
                    worlds: Array.isArray(d.worlds) ? d.worlds : [],
                    personas: Array.isArray(d.personas) ? d.personas : [],
                    library_personas: Array.isArray(d.library_personas) ? d.library_personas : [],
                    resume: d.resume || null,
                });
            } catch {
                /* HomeScreen fetchCatalog retries after splash clears */
            } finally {
                if (!cancelled) setCatalogBootSettled(true);
            }
        })();
        return () => {
            cancelled = true;
        };
    }, [bootstrapDone, serverUnreachable, catalogBootSettled, onCatalogLoaded]);

    const loadSession = useCallback(async (sid) => {
        const id = String(sid || '').trim();
        if (!id) return false;
        if (sessionId === id && isSetup) return true;
        playNavLockRef.current = 'entering';
        let loaded = false;
        try {
            loaded = await _hookLoadSession(id, {
                setIsSetup, setNavActiveView, setMusicPlaybackActive,
                setWorldName, setUserChar, setUserCharLabel, setPersonaId, setSessionLabel, setWorldConfig,
                setSessionSystems, setUseInventory,
            });
        } catch {
            loaded = false;
        }
        if (loaded !== true) {
            if (playNavLockRef.current === 'entering') playNavLockRef.current = null;
            return false;
        }
        writeResumeSessionId(id);
        setNavActiveView('CHAT');
        if (isPlayNarrow()) {
            setLeftWingOpen(false);
            setRightWingOpen(false);
        }
        navigate(`/play?session=${encodeURIComponent(id)}`, { replace: true });
        return true;
    }, [_hookLoadSession, navigate, setSessionSystems, setUseInventory, sessionId, isSetup, setLeftWingOpen, setRightWingOpen]);

    const renameSession = useCallback(async (sid, label) => {
        const ok = await _hookRenameSession(sid, label);
        if (ok && sid === sessionId) setSessionLabel(String(label ?? '').trim());
        return ok;
    }, [_hookRenameSession, sessionId]);

    const parkPlaySession = useCallback(async (targetView = 'HOME') => {
        setLeftWingOpen(false);
        setRightWingOpen(false);
        const result = await _hookParkPlaySession({
            setIsSetup, setNavActiveView, setMusicPlaybackActive, setInitError,
        }, targetView);
        if (!result?.ok) {
            notify('Could not save before leaving.', 'error');
        } else {
            setSessionLabel('');
        }
        return result;
    }, [_hookParkPlaySession, notify, setLeftWingOpen, setRightWingOpen]);

    const showGlobalNav = bootstrapDone && !serverUnreachable;
    const hasResumableChat = savedSessions.some((s) => Boolean(s?.session_id));
    const canOpenChat = isSetup || hasResumableChat;
    const hasAnyBackend = Boolean(health?.has_any_backend);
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
        parkPlaySession('HOME').then((parked) => {
            if (!parked?.ok) return;
            clearResumeSessionId();
            browserBackParkRef.current = false;
        }).finally(() => {
            playNavLockRef.current = null;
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
        setIsImportMenuOpen(false);
        if (view === 'HOME') {
            setLeftWingOpen(false);
            setRightWingOpen(false);
            setStudioOpenTarget(null);
            if (isSetup) {
                playNavLockRef.current = 'leaving';
                const parked = await parkPlaySession('HOME');
                playNavLockRef.current = null;
                if (!parked?.ok) return;
            }
            playNavLockRef.current = 'leaving';
            clearResumeSessionId();
            setNavActiveView('HOME');
            navigate('/', { replace: true });
            playNavLockRef.current = null;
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
            if (isSetup) {
                void refreshLiveHudAfterRevert?.();
            }
            return;
        }
        if (view === 'STUDIO') {
            setLeftWingOpen(false);
            setRightWingOpen(false);
            setStudioCreationType(null);
            setStudioOpenTarget(null);
            setNavActiveView('STUDIO');
            navigate('/studio');
            return;
        }
        if (view === 'SETTINGS') {
            setLeftWingOpen(false);
            setRightWingOpen(false);
            setNavActiveView('SETTINGS');
            navigate('/settings');
        }
    };

    const openSetup = () => {
        if (!isHostBrowser()) {
            notify('Set this up on the computer that runs ElephantTavern.', 'info');
            return;
        }
        setSetupOpen(true);
        if (navActiveView !== 'CHAT' && navActiveView !== 'HOME') {
            void navigateView('HOME');
        }
    };

    const handleSetupAction = useCallback((action) => {
        if (action && typeof action === 'object' && action.kind === 'talk') {
            setTalkAfterCardImport(false);
            const overrides = buildQuickTalkOverrides({
                persona: action.persona,
                catalog: cachedCatalog,
            });
            if (overrides) {
                void performInit(null, overrides);
                return;
            }
            if (navActiveView !== 'HOME') {
                void navigateView('HOME');
            }
            return;
        }
        const key = String(action || '').trim();
        setTalkAfterCardImport(key === 'import-card');
        if (key === 'demo-crossing') {
            void loadSession('demo_ashfall_crossing');
            return;
        }
        if (key === 'import-st' || key === 'import-card') {
            setPendingImportTab(key === 'import-st' ? 'st' : 'card');
            if (navActiveView !== 'HOME') {
                void navigateView('HOME');
            }
            return;
        }
        if (navActiveView !== 'HOME') {
            void navigateView('HOME');
        }
    }, [cachedCatalog, loadSession, navigateView, navActiveView, performInit]);

    const startProductTour = () => {
        setTourPack({ steps: HOME_GUIDE_STEPS, persist: false });
        void navigateView('HOME');
    };

    const startStudioGuide = () => {
        setStudioGuideOpen(true);
        void navigateView('STUDIO');
    };

    const startStudioTour = () => {
        setStudioGuideOpen(false);
        setTourPack({ steps: STUDIO_GUIDE_STEPS, persist: false });
        void navigateView('STUDIO');
    };

    const startModelsGuide = () => {
        setTourPack({ steps: MODELS_GUIDE_STEPS, persist: false });
        void navigateView('SETTINGS');
    };

    const startChatGuide = () => {
        clearChatTourDone();
        setTourPack({ steps: CHAT_GUIDE_STEPS, persist: 'chat' });
        void navigateView('CHAT');
    };

    const endTour = () => {
        setTourPack(null);
    };

    /** Tour-aware navigation: switch screen, then optionally focus a Studio entry or Chat drawer. */
    const navigateTour = useCallback(async (view, step) => {
        await navigateView(view);
        if (view === 'SETTINGS' && step?.target) {
            const settingsTab = {
                'settings-prose-markers': 'writing',
                'settings-prompts': 'prompts',
                'settings-keys': 'models',
                'settings-assign': 'models',
            }[step.target];
            if (settingsTab) {
                window.dispatchEvent(new CustomEvent('et-settings-tab', { detail: settingsTab }));
            }
        }
        if (view === 'CHAT' && step?.playFocus != null) {
            const focus = step.playFocus;
            if (focus === 'left') {
                setRightWingOpen(false);
                setLeftWingTab('social');
                setLeftWingOpen(true);
            } else if (focus === 'look') {
                setRightWingOpen(false);
                setLeftWingTab('ambiance');
                setLeftWingOpen(true);
            } else if (focus === 'right') {
                setLeftWingOpen(false);
                setRightWingTab('vitals');
                setRightWingOpen(true);
            } else {
                setLeftWingOpen(false);
                setRightWingOpen(false);
            }
        }
        if (view !== 'STUDIO' || !step?.studioFocus) return;
        const focus = step.studioFocus;
        if (focus === 'character') {
            const c = (studioCharacters || [])[0];
            if (c?.char_id) {
                setStudioOpenTarget({
                    type: 'character',
                    worldId: c.world_id || 'standalone',
                    charId: c.char_id,
                });
            } else {
                setStudioOpenTarget({ type: 'section', section: 'characters' });
            }
            return;
        }
        if (focus === 'world') {
            const w = (studioWorlds || []).find((id) => id && id !== 'standalone');
            if (w) setStudioOpenTarget({ type: 'world', worldId: w });
            else setStudioOpenTarget({ type: 'section', section: 'worlds' });
            return;
        }
        if (['characters', 'worlds', 'techniques', 'items', 'tracks', 'status'].includes(focus)) {
            setStudioOpenTarget({ type: 'section', section: focus });
        }
    }, [navigateView, studioCharacters, studioWorlds, setLeftWingOpen, setLeftWingTab, setRightWingOpen, setRightWingTab]);

    // Phone Settings has no keys/assign/usage targets, so the Settings guide stays off.
    const simplifiedSettings = !isHostBrowser();

    const screenHelp =
        navActiveView === 'STUDIO'
            ? { onHelp: startStudioGuide, helpLabel: 'Studio guide' }
            : navActiveView === 'SETTINGS'
              ? simplifiedSettings
                  ? { onHelp: null, helpLabel: 'Help' }
                  : { onHelp: startModelsGuide, helpLabel: 'Settings guide' }
              : navActiveView === 'HOME'
                ? { onHelp: startProductTour, helpLabel: 'Getting started' }
                : navActiveView === 'CHAT'
                  ? { onHelp: startChatGuide, helpLabel: 'Around Chat' }
                  : { onHelp: null, helpLabel: 'Help' };

    const forgePick = (creationType) => {
        setIsImportMenuOpen(false);
        setStudioOpenTarget(null);
        setStudioCreationType(creationType);
        setNavActiveView('STUDIO');
        navigate('/studio');
    };

    const openImportFromNav = useCallback((pick) => {
        setIsImportMenuOpen(false);
        const tab = pick === 'st' || (ST_EXTENSION_HOST_ENABLED && pick === 'ext') || pick === 'chat' || pick === 'card' || pick === 'obsidian' ? pick : 'card';
        setPendingImportTab(tab);
        if (navActiveView !== 'HOME') {
            void navigateView('HOME');
        }
    }, [navActiveView, navigateView]);

    const resetFirstRunSetup = useCallback(async ({ clearKeys = false } = {}) => {
        if (!isHostBrowser()) {
            notify('Do this on the computer that runs ElephantTavern.', 'info');
            return;
        }
        const wipeKeys = Boolean(clearKeys);
        const ok = await modalConfirm({
            title: wipeKeys ? 'Clear keys and reopen Setup?' : 'Reopen first-run Setup?',
            message: wipeKeys
                ? 'Clears saved API keys on this PC, forgets Setup/Chat tour flags, and opens the Setup sheet again. Worlds, chats, and library files stay.'
                : 'Forgets Setup/Chat tour flags and opens the Setup sheet again. Keys and library stay.',
            confirmText: wipeKeys ? 'Clear keys & Setup' : 'Show Setup',
            cancelText: 'Cancel',
        });
        if (!ok) return;
        clearTourDone();
        clearChatTourDone();
        setTourPack(null);
        if (wipeKeys) {
            const keyNames = [
                'OPENROUTER_API_KEY',
                'GROQ_API_KEY',
                'OPENAI_API_KEY',
                'ANTHROPIC_API_KEY',
                'GEMINI_API_KEY',
                'CEREBRAS_API_KEY',
                'SAMBANOVA_API_KEY',
                'MISTRAL_API_KEY',
                'GITHUB_MODELS_TOKEN',
                'COHERE_API_KEY',
            ];
            await Promise.allSettled(
                keyNames.map((name) => fetch(`${API_BASE}/api/keys/${name}`, { method: 'DELETE' })),
            );
            await loadHealth();
        }
        setSetupOpen(true);
        if (navActiveView !== 'HOME') {
            void navigateView('HOME');
        }
        notify(wipeKeys ? 'Keys cleared. Setup is open.' : 'Setup is open again.', 'success');
    }, [modalConfirm, navActiveView, navigateView, notify, loadHealth]);

    const openStudioFromHome = useCallback((target) => {
        setIsImportMenuOpen(false);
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

    const toggleImportMenu = (forced) => {
        if (typeof forced === 'boolean') {
            setIsImportMenuOpen(forced);
        } else {
            setIsImportMenuOpen((o) => !o);
        }
    };

    const shellAmbient =
        navActiveView === 'STUDIO' ? 'studio' : navActiveView === 'SETTINGS' ? 'settings' : 'home';

    const homeStillLoading =
        !isSetup
        && navActiveView === 'HOME'
        && (!sessionsLoaded || !catalogBootSettled);
    const spoolingHome = !bootGiveUp && !isSetup && !serverUnreachable && (!bootstrapDone || homeStillLoading);

    useEffect(() => {
        // One static splash for the whole boot. Hide it for real UI (home, errors, play).
        setBootSplashVisible(spoolingHome);
    }, [spoolingHome]);

    useEffect(() => {
        if (serverUnreachable) setBootSplashVisible(false);
    }, [serverUnreachable]);

    useEffect(() => {
        if (!ST_EXTENSION_HOST_ENABLED) return;
        if (!bootstrapDone || serverUnreachable) return;
        const stScriptUrl = `${window.location.origin}/script.js`;
        void import(/* @vite-ignore */ stScriptUrl)
            .then(() => autoLoadRegisteredStExtensions())
            .then((outcomes) => {
                window.__etStExtOutcomes = outcomes;
                window.dispatchEvent(new CustomEvent('et-st-ext-outcomes', { detail: outcomes }));
            })
            .catch(() => {});
    }, [bootstrapDone, serverUnreachable]);

    useEffect(() => {
        const real = document.querySelector('#chat.scroll-host');
        const placeholder = document.querySelector('#chat[data-et-st-chat-placeholder]');
        if (real && placeholder && placeholder !== real) placeholder.remove();
    });

    const homeScreen = (
        <HomeScreen
            apiBase={API_BASE}
            savedSessions={savedSessions}
            sessionsLoaded={sessionsLoaded}
            loadSession={loadSession}
            launchFromHome={(overrides) => performInit(null, overrides)}
            setWorldName={setWorldName}
            setRosterNonce={setRosterNonce}
            isDemoMode={isDemoMode}
            initError={initError}
            onDismissInitError={() => setInitError('')}
            loading={loading}
            deleteSession={deleteSession}
            exportSession={exportSession}
            renameSession={renameSession}
            hasAnyBackend={hasAnyBackend}
            onNeedBackend={openSetup}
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
            refetchSessions={refetchSessions}
            initialCatalog={cachedCatalog}
            initialHydrated={catalogHydrated}
            onCatalogLoaded={onCatalogLoaded}
            pendingWorldDeployId={pendingWorldDeployId}
            onPendingWorldDeployHandled={() => setPendingWorldDeployId(null)}
            pendingImportTab={pendingImportTab}
            onPendingImportHandled={() => setPendingImportTab(null)}
            talkAfterCardImport={talkAfterCardImport}
            onTalkAfterCardImportHandled={() => setTalkAfterCardImport(false)}
        />
    );

    if (!isSetup) {
        if (serverUnreachable) {
            return (
                <div className="app-shell app-shell--setup et-server-down" data-ambient="home">
                    <div className="setup-card et-server-down__panel">
                        <h1 className="setup-screen-title">Backend isn&apos;t running</h1>
                        <p>
                            Open ElephantTavern again on this computer. Chat needs the app that holds your keys.
                        </p>
                        <p>
                            A source checkout is the developer path. From that project folder, run{' '}
                            <code className="et-backend-gate__code">npm start</code>.
                        </p>
                        <p>
                            On a phone, start the engine on the PC first, then open Settings → Phone
                            and scan the QR. Keys stay on the computer.
                        </p>
                        <PrimaryButton type="button" className="setup-btn" onClick={() => loadHealth()}>
                            Retry
                        </PrimaryButton>
                    </div>
                </div>
            );
        }

        if (spoolingHome) {
            return null;
        }

        const setupBody =
            navActiveView === 'CHAT' ? (
                loading ? (
                    <div className="et-bootstrap-loading" role="status" aria-live="polite" aria-busy="true">
                        <EtInlineSpinner />
                        Opening chat…
                    </div>
                ) : (
                    <ChatGateView
                        onGoHome={() => navigateView('HOME')}
                        onResumeLatest={
                            latestResumableSessionId
                                ? () => { void loadSession(latestResumableSessionId); }
                                : undefined
                        }
                    />
                )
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
                    onResetSetup={resetFirstRunSetup}
                />
            ) : (
                homeScreen
            );

        return (
            <div
                className={`app-shell app-shell--setup ${showGlobalNav ? 'et-has-global-nav' : ''}`}
                data-ambient={shellAmbient}
                data-nav={navActiveView}
            >
                {showGlobalNav ? (
                    <GlobalNavbar
                        activeView={navActiveView}
                        onNavigate={navigateView}
                        isImportMenuOpen={isImportMenuOpen}
                        onImportMenuToggle={toggleImportMenu}
                        onImportPick={openImportFromNav}
                        canOpenChat={canOpenChat}
                        onHelp={screenHelp.onHelp}
                        helpLabel={screenHelp.helpLabel}
                    />
                ) : null}
                <div
                    className="et-nav-screen screen-enter"
                >
                    {setupBody}
                </div>
                {setupOpen ? (
                    <SetupSheet
                        apiBase={API_BASE}
                        open
                        persistDone
                        onClose={() => setSetupOpen(false)}
                        onReady={() => { void loadHealth(); }}
                        onAction={handleSetupAction}
                        talkCharacters={talkCharacters}
                    />
                ) : null}
                {tourPack ? (
                    <ProductTour
                        active
                        steps={tourPack.steps}
                        persistDone={tourPack.persist}
                        onNavigate={navigateTour}
                        onComplete={endTour}
                    />
                ) : null}
                <StudioGuidePanel
                    open={studioGuideOpen}
                    onClose={() => setStudioGuideOpen(false)}
                    onStartTour={startStudioTour}
                />
        </div>
    );
    }

    return (
        <div
            className={`app-shell app-shell--play ${showGlobalNav ? 'et-has-global-nav' : ''}`}
            data-ambient={shellAmbient}
            data-nav={navActiveView}
            data-lp-open={leftWingOpen ? 'true' : 'false'}
            data-rp-open={rightWingOpen ? 'true' : 'false'}
            data-view-mode={viewMode}
            data-play-bg={playBackgroundDataUrl ? 'true' : 'false'}
        >
            <ApiStatusPoller enabled={isSetup && !loading} />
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
                    isImportMenuOpen={isImportMenuOpen}
                    onImportMenuToggle={toggleImportMenu}
                    onImportPick={openImportFromNav}
                    canOpenChat={canOpenChat}
                    onHelp={screenHelp.onHelp}
                    helpLabel={screenHelp.helpLabel}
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
                        onResetSetup={resetFirstRunSetup}
                    />
                </div>
            ) : navActiveView === 'HOME' ? (
                <div key="play-home" className="et-play-nav-fill et-nav-screen screen-enter">
                    {homeScreen}
                </div>
            ) : (
            <div className="play-chrome">
                <div className="play-chrome-body">
                    <div
                        className="play-panel play-panel--chat"
                        id="play-panel-chat"
                        hidden={playTopTab !== 'chat'}
                    >
                        <PlayChatChrome
                            worldName={worldName}
                            worldConfig={worldConfig}
                            userChar={userChar}
                            userCharLabel={userCharLabel}
                            personaId={personaId}
                            onRewindTurn={handleRewindTurn}
                            onBranchTurn={handleBranchTurn}
                            directStatEdit={directStatEdit}
                            setDirectStatEdit={setDirectStatEdit}
                            fontMode={fontMode}
                            setFontMode={setFontMode}
                            proseSize={proseSize}
                            setProseSize={setProseSize}
                            smartBgm={smartBgm}
                            setSmartBgm={setSmartBgm}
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
                            sessionLabel={sessionLabel}
                            onMemoryHoverEngineTurn={jumpToEngineTurn}
                            savedSessions={savedSessions}
                            loadSession={loadSession}
                            deleteSession={handleDeleteSession}
                            playMode={playMode}
                            setPlayTopTab={setPlayTopTab}
                            leftWingOpen={leftWingOpen}
                            leftWingTab={leftWingTab}
                            setLeftWingOpen={setLeftWingOpen}
                            setLeftWingTab={setLeftWingTab}
                            rightWingOpen={rightWingOpen}
                            rightWingTab={rightWingTab}
                            setRightWingOpen={setRightWingOpen}
                            setRightWingTab={setRightWingTab}
                            onOpenModelSettings={() => {
                                setNavActiveView('SETTINGS');
                            }}
                            onOpenStudioCharacter={async ({ worldId, charId }) => {
                                if (!charId) return;
                                await navigateView('STUDIO');
                                setStudioOpenTarget({
                                    type: 'character',
                                    worldId: worldId || worldName || 'standalone',
                                    charId,
                                });
                            }}
                            playBackgroundDataUrl={playBackgroundDataUrl}
                            setPlayBackgroundDataUrl={setPlayBackgroundDataUrl}
                            onHelp={screenHelp.onHelp}
                            helpLabel={screenHelp.helpLabel}
                            onFindOpen={openFind}
                            narrative={
                                <div id="sheld" className="play-main-column">
                                    <div id="chat" ref={setScrollHostRef} className="scroll-host">
                                        {turns.length === 0 && !loading && (
                                            <div className="play-empty-wrap">
                                                <p className="empty empty--play">Say something whenever you are ready.</p>
                                            </div>
                                        )}
                                        {turns.length === 0 && loading && (
                                            <div className="play-empty-wrap">
                                                <PlayChatSpinner />
                                            </div>
                                        )}
                                        <PlayTurnList
                                            ref={turnListRef}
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
                                            backendReady={hasAnyBackend}
                                            patchLatestTurn={patchLatestTurn}
                                            patchTurnAt={patchTurnAt}
                                            onRewindTurn={handleRewindTurn}
                                            onBranchTurn={handleBranchTurn}
                                            onCopyMessage={handleCopyMessage}
                                            onDeleteTurn={handleDeleteTurn}
                                            pinnedMessages={pinnedMessages}
                                            onTogglePin={toggleMessagePin}
                                            styleFeedbackByTurn={styleFeedbackByTurn}
                                            onRateNarration={rateNarrationStyle}
                                            scrollParentRef={scrollRef}
                                            scrollHostEpoch={scrollHostEpoch}
                                            turnPagination={turnPagination}
                                            loadingOlderTurns={loadingOlderTurns}
                                            fetchOlderTurns={fetchOlderTurns}
                                            onAtBottomChange={handleTurnListAtBottom}
                                            findQuery={findOpen ? findQuery.trim() : ''}
                                            findHits={findHits}
                                            findCursor={findCursorSafe}
                                        />
                </div>
                <JumpToBottomFab visible={showJumpBottom} onClick={jumpToBottom} />
                <PlayInputDock
                    loading={loading}
                    generating={generating}
                    suggesting={suggesting}
                    playTurnProof={playTurnProof}
                    onSubmit={submitTurn}
                    onStop={stopTurn}
                    onSuggest={suggestReply}
                    onStopSuggest={stopSuggest}
                    analystStrict={Boolean(sessionSystems?.analyst_strict)}
                    analystPending={analystStripPending}
                    onStateReverted={refreshLiveHudAfterRevert}
                    godPaused={Boolean(leftWingOpen && leftWingTab === 'god' && directStatEdit)}
                    backendReady={hasAnyBackend}
                    onNeedBackend={openSetup}
                    findOpen={findOpen}
                    findQuery={findQuery}
                    findCount={findHits.length}
                    findIndex={findHits.length ? findCursorSafe + 1 : 0}
                    onFindOpen={openFind}
                    onFindQuery={setFindQuery}
                    onFindStep={stepFind}
                    onFindClose={closeFind}
                />
            </div>
                            }
                        />
            </div>

                    <div
                        className="play-panel play-panel--advanced"
                        id="play-panel-advanced"
                        hidden={playTopTab !== 'advanced'}
                    >
                        <AdvancedPanel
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
                        />
                    </div>
                </div>
            </div>
            )}
            {setupOpen ? (
                <SetupSheet
                    apiBase={API_BASE}
                    open
                    persistDone
                    onClose={() => setSetupOpen(false)}
                    onReady={() => { void loadHealth(); }}
                    onAction={handleSetupAction}
                    talkCharacters={talkCharacters}
                />
            ) : null}
            {tourPack ? (
                <ProductTour
                    active
                    steps={tourPack.steps}
                    persistDone={tourPack.persist}
                    onNavigate={navigateTour}
                    onComplete={endTour}
                />
            ) : null}
            <StudioGuidePanel
                open={studioGuideOpen}
                onClose={() => setStudioGuideOpen(false)}
                onStartTour={startStudioTour}
            />
        </div>
    );
}

export default function App() {
    return (
        <PairClaimGate>
            <BootstrapProvider>
                <BrowserRouter>
                    <SessionProvider>
                        <div id="movingDivs" className="et-st-moving-divs" />
                        <div id="et-st-extension-home">
                            <div id="et-st-extension-mount">
                                <div id="summarize_container" />
                                <div id="vectors_container" />
                                <div id="regex_container" />
                                <div id="qr--settings" />
                                <div id="extensions_settings" />
                                <div id="extensions_settings2" />
                                <div id="extensionsMenu" />
                                <div id="send_but" hidden />
                                <div id="rm_api_block" hidden />
                                <template id="generic_draggable_template">
                                    <div className="draggable" />
                                </template>
                            </div>
                        </div>
                        <AppPlayShell>
                            <AppContent />
                        </AppPlayShell>
                    </SessionProvider>
                </BrowserRouter>
            </BootstrapProvider>
        </PairClaimGate>
    );
}
