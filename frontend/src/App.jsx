import { useState, useEffect, useRef, useCallback, useMemo } from 'react';
import { useChatState } from './hooks/useChatState';
import { useNotifications } from './context/NotificationContext';
import MangaPage from './components/MangaPage';
import PlayChatChrome from './components/play/PlayChatChrome';
import { aiBlocksFromTurn } from './utils/turnEditing.js';
import { resolveUserDisplayName } from './utils/userDisplayName';
import RegularTurn from './components/RegularTurn';
import { getChapterName, chapterNumberFromTurn } from './utils/chapterNames';
import SetupHub from './setup/SetupHub';
import HomeScreen from './home/HomeScreen';
import SetupNewRun from './setup/SetupNewRun';
import SetupSessionsScreen from './setup/SetupSessionsScreen';
import SetupWorldBuilderScreen from './setup/SetupWorldBuilderScreen';
import FirstRunChooser from './setup/FirstRunChooser';
import PlayChatSpinner from './components/play/PlayChatSpinner';
import AdvancedPanel, { loadDirectStatPref } from './components/play/AdvancedPanel';
import { resolvePortraitUrl } from './utils/portraitUrl';
import {
    applyPlayPreferences,
    loadCustomFont,
    loadFontMode,
    loadProseSize,
    loadSmartBgm,
    loadSmartBgmAutoplay,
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

import { API_BASE } from './utils/apiBase';
const LS_PLAY_BG = 'ET_PLAY_BG_DATAURL';
const LS_ET_WORLD_SELECTED = 'ET_WORLD_SELECTED';

function readActiveDraft(turn) {
    if (!turn || !Array.isArray(turn.drafts) || turn.drafts.length === 0) return null;
    const raw = Number(turn.active_draft_index ?? 0);
    const idx = Number.isFinite(raw) ? Math.max(0, Math.min(turn.drafts.length - 1, raw)) : 0;
    return { draft: turn.drafts[idx] || null, idx };
}



function loadPlayBackground() {
    try {
        return localStorage.getItem(LS_PLAY_BG) || '';
    } catch {
        return '';
    }
}

const SLASH_COMMANDS = [
    { command: '/help', description: 'All commands', syntax: '/help' },
    { command: '/spawn', description: 'Spawn character', syntax: '/spawn "CharacterName"' },
    { command: '/damage', description: 'Damage', syntax: '/damage amount character' },
    { command: '/heal', description: 'Heal', syntax: '/heal amount character' },
    { command: '/condition', description: 'Apply status', syntax: '/condition "effect" duration character' },
    { command: '/remove', description: 'Remove from scene', syntax: '/remove character' },
    { command: '/dead', description: 'Remove (alias)', syntax: '/dead character' },
    { command: '/good', description: 'Mark narration good', syntax: '/good optional note' },
    { command: '/bad', description: 'Mark narration bad', syntax: '/bad optional note' },
    { command: '/give', description: 'Give item', syntax: '/give "Character Name" "Item name"' },
    { command: '/take', description: 'Take item', syntax: '/take "Character Name" item_id_or_name' },
    { command: '/inv', description: 'List inventory', syntax: '/inv  or  /inv CharacterName' },
    { command: '/ginv', description: 'Global inventory', syntax: '/ginv' },
    { command: '/gadd', description: 'Add global item', syntax: '/gadd "Item name"' },
    { command: '/guse', description: 'Use global item', syntax: '/guse "Item name"' },
    { command: '/time', description: 'Set time', syntax: '/time 14:30' },
    { command: '/day', description: 'Set day', syntax: '/day 3' },
    { command: '/location', description: 'Rename location', syntax: '/location Market square' },
    { command: '/scene', description: 'Rename scene', syntax: '/scene Tavern' },
    { command: '/weekday', description: 'Set weekday', syntax: '/weekday fri' },
    { command: '/weather', description: 'Set weather', syntax: '/weather light rain' },
    { command: '/chapter', description: 'Turns per chapter', syntax: '/chapter 20' },
];

export default function App() {
    const { notify, confirm: modalConfirm, prompt: modalPrompt } = useNotifications();

    const {
        turns,
        characters,
        scene, setScene,
        input, setInput,
        loading,
        turnCount,
        worldState,
        turnLog,
        eventLog,
        lastDiagnostics,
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
        importSession: _hookImportSession,
        syncProgression,
        rewindToTurn: _hookRewindToTurn,
        deleteTurn: _hookDeleteTurn,
        branchFromTurn: _hookBranchFromTurn,
    } = useChatState({ onNotify: notify });

    const [isSetup, setIsSetup] = useState(false);
    const [isDemoMode, setIsDemoMode] = useState(false);
    const [smartBgm, setSmartBgm] = useState(() => loadSmartBgm());
    const [smartBgmAutoplay, setSmartBgmAutoplay] = useState(() => loadSmartBgmAutoplay());
    const [musicMeta, setMusicMeta] = useState({});
    const [apiStatus, setApiStatus] = useState({ groq: "ACTIVE", reset_time: "" });
    const [worldConfig, setWorldConfig] = useState({});

    const [roster, setRoster] = useState([]);
    const [worldName, setWorldName] = useState('');
    const [userChar, setUserChar] = useState('');
    const [userCharLabel, setUserCharLabel] = useState('');
    const [personaId, setPersonaId] = useState('');

    useEffect(() => {
        if (!userChar || userCharLabel) return;
        const resolved = resolveUserDisplayName(userChar, characters, '');
        if (resolved && resolved.toLowerCase() !== String(userChar).toLowerCase()) {
            setUserCharLabel(resolved);
        }
    }, [userChar, characters, userCharLabel]);
    const [npcList, setNpcList] = useState([]);
    const [startChapter, setStartChapter] = useState('');
    const [sessionLabel, setSessionLabel] = useState('');

    const [leftWingOpen, setLeftWingOpen] = useState(true);
    const [leftWingTab, setLeftWingTab] = useState('social');
    const [rightWingOpen, setRightWingOpen] = useState(true);
    const [rightWingTab, setRightWingTab] = useState('vitals');
    const [playTopTab, setPlayTopTab] = useState('chat');
    const [directStatEdit, setDirectStatEdit] = useState(() => loadDirectStatPref());
    const [fontMode, setFontMode] = useState(() => loadFontMode());
    const [customFont, setCustomFont] = useState(() => loadCustomFont());
    const [proseSize, setProseSize] = useState(() => loadProseSize());
    const [viewMode, setViewMode] = useState('reader');
    const [rosterNonce, setRosterNonce] = useState(0);
    const [setupRoute, setSetupRoute] = useState('home');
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
    const [sessionSystems, setSessionSystems] = useState({
        inventory: true,
        techniques: true,
        npc_intent: true,
        rules_validation: true,
        analyst: true,
        memory: true,
    });
    const [playBackgroundDataUrl, setPlayBackgroundDataUrl] = useState(() => loadPlayBackground());

    const [health, setHealth] = useState(null);
    const [serverUnreachable, setServerUnreachable] = useState(false);
    const [bootstrapDone, setBootstrapDone] = useState(false);
    const [initError, setInitError] = useState('');
    const [degradedHealthDismissed, setDegradedHealthDismissed] = useState(false);
    const [rosterFetchFailed, setRosterFetchFailed] = useState(false);


    const [navActiveView, setNavActiveView] = useState('HOME');
    const [settingsTab, setSettingsTab] = useState('advanced');
    const [isForgeMenuOpen, setIsForgeMenuOpen] = useState(false);
    const [studioCreationType, setStudioCreationType] = useState(null);
    const [studioOpenTarget, setStudioOpenTarget] = useState(null);

    const [cachedCatalog, setCachedCatalog] = useState({ worlds: [], personas: [], resume: null });
    const [catalogHydrated, setCatalogHydrated] = useState(false);

    const onCatalogLoaded = useCallback((newCat) => {
        setCachedCatalog(newCat);
        setCatalogHydrated(true);
    }, []);
    const [studioCharacters, setStudioCharacters] = useState([]);
    const [studioWorlds, setStudioWorlds] = useState([]);

    const initialHealthDoneRef = useRef(false);
    const prevTurnForChapterRef = useRef(null);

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

    const loadHealth = useCallback(async () => {
        if (!initialHealthDoneRef.current) {
            setBootstrapDone(false);
        }
        try {
            const ping = await fetch(`${API_BASE}/api/ping`, { signal: AbortSignal.timeout(4000) });
            if (!ping.ok) throw new Error('ping failed');
            const r = await fetch(`${API_BASE}/api/health`, { signal: AbortSignal.timeout(12000) });
            if (!r.ok) throw new Error('bad status');
            setHealth(await r.json());
            setServerUnreachable(false);
        } catch {
            setServerUnreachable(true);
            if (!initialHealthDoneRef.current) {
                setHealth(null);
            }
        } finally {
            initialHealthDoneRef.current = true;
            setBootstrapDone(true);
        }
    }, []);

    useEffect(() => {
        loadHealth();
    }, [loadHealth]);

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
        if (!sessionsLoaded || !bootstrapDone || !health?.has_any_backend || serverUnreachable) return;
        setSetupRoute((r) => (r === 'sessions' ? 'sessions' : 'home'));
    }, [sessionsLoaded, bootstrapDone, health, serverUnreachable]);

    useEffect(() => {
        if (!sessionsLoaded) return;
        if (savedSessions.length > 0) {
            setSetupRoute((r) => (r === 'first-run' ? 'home' : r));
        }
    }, [savedSessions.length, sessionsLoaded]);

    useEffect(() => {
        if (['first-run', 'new-run', 'worlds', 'hub'].includes(setupRoute)) {
            setSetupRoute('home');
        }
    }, [setupRoute]);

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


    const [showCommandHelp, setShowCommandHelp] = useState(false);
    const [filteredCommands, setFilteredCommands] = useState([]);
    const [selectedCommandIndex, setSelectedCommandIndex] = useState(0);
    const [parameterSuggestions, setParameterSuggestions] = useState([]);
    const [selectedParamIndex, setSelectedParamIndex] = useState(0);
    const [showParamSuggestions, setShowParamSuggestions] = useState(false);


    const [tracks, setTracks] = useState([]);
    const [currentTrack, setCurrentTrack] = useState('');
    const [isMuted, setIsMuted] = useState(false);
    const [musicPlaybackActive, setMusicPlaybackActive] = useState(false);
    const audioRef = useRef(null);


    const scrollRef = useRef(null);
    const commandMenuRef = useRef(null);
    const paramMenuRef = useRef(null);
    const flashTurnTimerRef = useRef(null);
    const [flashTurnIdx, setFlashTurnIdx] = useState(null);


    useEffect(() => {
        const isHelp = input === '?' || input.trim() === '/help';
        const menuLen = isHelp ? SLASH_COMMANDS.length : filteredCommands.length;
        if ((!input.startsWith('/') && !isHelp) || menuLen === 0) return;
        const root = commandMenuRef.current;
        if (!root) return;
        const el = root.querySelector(`[data-ac-index="${selectedCommandIndex}"]`);
        el?.scrollIntoView({ block: 'nearest', behavior: 'smooth' });
    }, [selectedCommandIndex, filteredCommands, input]);

    useEffect(() => {
        if (!showParamSuggestions || parameterSuggestions.length === 0) return;
        const root = paramMenuRef.current;
        if (!root) return;
        const el = root.querySelector(`[data-ac-index="${selectedParamIndex}"]`);
        el?.scrollIntoView({ block: 'nearest', behavior: 'smooth' });
    }, [selectedParamIndex, parameterSuggestions, showParamSuggestions]);

    const handleInputChange = (e) => {
        const value = e.target.value;
        setInput(value);
        
        if (value.startsWith('/')) {
            const parts = value.trim().split(' ');
            const command = parts[0].toLowerCase();
            
            if (parts.length === 1) {
                const filtered = SLASH_COMMANDS.filter(cmd => 
                    cmd.command.toLowerCase().startsWith(command)
                );
                setFilteredCommands(filtered);
                setSelectedCommandIndex(0);
                setShowCommandHelp(true);
                setShowParamSuggestions(false);
            } 
            else if (parts.length >= 2) {
                setShowCommandHelp(false);
                const currentParam = parts[parts.length - 1].toLowerCase();
                
                if (command === '/spawn') {
                    const availableChars = roster.filter(name => 
                        !characters.some(char => char.name.toLowerCase() === name.toLowerCase())
                    );
                    const filteredChars = availableChars.filter(name => 
                        name.toLowerCase().includes(currentParam.replace(/"/g, ''))
                    );
                    setParameterSuggestions(filteredChars);
                    setShowParamSuggestions(true);
                } 
                else if (command === '/damage' || command === '/heal' || command === '/remove' || command === '/dead' || command === '/give' || command === '/take' || command === '/inv') {
                    const currentChars = characters.map(char => char.name);
                    const filteredChars = currentChars.filter(name => 
                        name.toLowerCase().includes(currentParam)
                    );
                    setParameterSuggestions(filteredChars);
                    setShowParamSuggestions(true);
                }
                else if (command === '/condition') {
                    const statusEffects = ['stunned', 'burnout', 'paralyzed', 'unconscious', 'frozen', 'incapacitated', 'bleeding', 'poisoned', 'burning'];
                    const filteredEffects = statusEffects.filter(effect => 
                        effect.toLowerCase().includes(currentParam.replace(/"/g, ''))
                    );
                    setParameterSuggestions(filteredEffects);
                    setShowParamSuggestions(true);
                }
                else {
                    setShowParamSuggestions(false);
                }
                setSelectedParamIndex(0);
            }
        } else if (value === '?' || value.trim() === '/help') {
            setFilteredCommands(SLASH_COMMANDS);
            setSelectedCommandIndex(0);
            setShowCommandHelp(true);
            setShowParamSuggestions(false);
        } else {
            setFilteredCommands([]);
            setShowCommandHelp(false);
            setShowParamSuggestions(false);
        }
    };

    const isFullSlashHelp = input === '?' || input.trim() === '/help';
    const slashMenuCommands = isFullSlashHelp ? SLASH_COMMANDS : filteredCommands;
    const showSlashCommandMenu = showCommandHelp && slashMenuCommands.length > 0
        && (input.startsWith('/') || isFullSlashHelp);

    const handleInputKeyDown = (e) => {
        if (e.key === 'Enter' && !e.shiftKey) {
            e.preventDefault();
            if (loading) return;
            const trimmed = input.trim();
            if (trimmed === '?' || trimmed === '/help') return;
            const form = e.currentTarget.closest('form');
            if (form && trimmed) form.requestSubmit();
            return;
        }
        handleKeyDown(e);
    };

    const handleKeyDown = (e) => {
        if (!input.startsWith('/') && !isFullSlashHelp) return;
        
        const parts = input.trim().split(' ');
        
        if ((parts.length === 1 || isFullSlashHelp) && slashMenuCommands.length > 0) {
            if (e.key === 'ArrowDown') {
                e.preventDefault();
                setSelectedCommandIndex(prev => (prev + 1) % slashMenuCommands.length);
            } else if (e.key === 'ArrowUp') {
                e.preventDefault();
                setSelectedCommandIndex(prev => (prev - 1 + slashMenuCommands.length) % slashMenuCommands.length);
            } else if (e.key === 'Tab') {
                e.preventDefault();
                if (slashMenuCommands[selectedCommandIndex]) {
                    setInput(slashMenuCommands[selectedCommandIndex].command + ' ');
                }
            } else if (e.key === 'Escape') {
                setShowCommandHelp(false);
                setFilteredCommands([]);
            }
        } 
        else if (parts.length >= 2 && showParamSuggestions && parameterSuggestions.length > 0) {
            if (e.key === 'ArrowDown') {
                e.preventDefault();
                setSelectedParamIndex(prev => (prev + 1) % parameterSuggestions.length);
            } else if (e.key === 'ArrowUp') {
                e.preventDefault();
                setSelectedParamIndex(prev => (prev - 1 + parameterSuggestions.length) % parameterSuggestions.length);
            } else if (e.key === 'Tab') {
                e.preventDefault();
                if (parameterSuggestions[selectedParamIndex]) {
                    const selectedParam = parameterSuggestions[selectedParamIndex];
                    const needsQuotes = selectedParam.includes(' ');
                    const paramToAdd = needsQuotes ? `"${selectedParam}"` : selectedParam;
                    const newInput = input.substring(0, input.lastIndexOf(' ') + 1) + paramToAdd;
                    setInput(newInput + (parts[0] === '/condition' && parts.length === 2 ? ' ' : ''));
                    setShowParamSuggestions(false);
                }
            } else if (e.key === 'Escape') {
                setShowParamSuggestions(false);
                setParameterSuggestions([]);
            }
        }
    };

    const selectCommand = (command) => {
        setInput(command + ' ');
        setShowCommandHelp(false);
        setFilteredCommands([]);
    };

    const selectParameter = (param) => {
        const parts = input.trim().split(' ');
        const needsQuotes = param.includes(' ');
        const paramToAdd = needsQuotes ? `"${param}"` : param;
        const newInput = input.substring(0, input.lastIndexOf(' ') + 1) + paramToAdd;
        setInput(newInput + (parts[0] === '/condition' && parts.length === 2 ? ' ' : ''));
        setShowParamSuggestions(false);
        setParameterSuggestions([]);
    };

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
        }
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
                setRosterFetchFailed(false);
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
                    setRosterFetchFailed(false);
                    applyRoster(names, false);
                    return;
                }
                setRosterFetchFailed(Boolean(data.warning) || !res.ok);
                applyRoster([], false);
            } catch {
                setRosterFetchFailed(true);
                applyRoster([], false);
            }
        };
        fetchRoster();
    }, [worldName, rosterNonce, isSetup]);

    const handleAuthoringSaved = (newWorld) => {
        if (newWorld) setWorldName(newWorld);
        setRosterNonce((n) => n + 1);
    };

    const handleUserChange = (e) => {
        const val = e.target.value;
        setUserChar(val);
        setNpcList(prev => prev.filter(n => n !== val));
    };

    const toggleNpc = (char) => {
        const low = char.toLowerCase();
        setNpcList(prev => {
            if (prev.includes(low)) {
                return prev.filter(n => n !== low);
            } else {
                return [...prev, low];
            }
        });
    };

    useEffect(() => {
        if (scrollRef.current) scrollRef.current.scrollTop = scrollRef.current.scrollHeight;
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
        setIsSetup, setSetupRoute, setNavActiveView, setMusicPlaybackActive,
        setWorldName, setUserChar, setUserCharLabel, setPersonaId, setSessionLabel, setWorldConfig, setInitError,
        setSessionSystems, setUseInventory,
    };
    const performInit = async (e, overrides = {}) => {
        await _hookPerformInit(e, overrides, {
            worldName, userChar, setupScene, npcList, playMode,
            sessionLabel, tokenEconomyPreset, useInventory, sessionSystems, roster,
            ..._uiSettersForInit,
        });
        setRightWingTab('vitals');
        setRightWingOpen(true);
    };

    const startEngine = (e) => performInit(e, {
        ...(String(startChapter || '').trim() ? { start_chapter_name: String(startChapter).trim() } : {}),
    });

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
        }, {
            worldName: sourceWorld,
            userChar: 'you',
            setupScene: scn,
            npcList: [],
            playMode: 'api',
            sessionLabel,
            tokenEconomyPreset,
            useInventory,
            sessionSystems,
            roster,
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
            setShowCommandHelp,
            setFilteredCommands,
            setShowParamSuggestions,
            setParameterSuggestions,
        });
    }, [_hookSubmitTurn, smartBgm, smartBgmAutoplay, musicPlaybackActive, musicMeta, currentTrack]);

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
        await _hookLoadSession(sid, {
            setIsSetup, setNavActiveView, setMusicPlaybackActive,
            setWorldName, setUserChar, setUserCharLabel, setPersonaId, setSessionLabel, setWorldConfig,
            setSessionSystems, setUseInventory,
        });
    }, [_hookLoadSession, setSessionSystems, setUseInventory]);

    const renameSession = useCallback(async (sid, label) => {
        const ok = await _hookRenameSession(sid, label);
        if (ok && sid === sessionId) setSessionLabel(String(label ?? '').trim());
        return ok;
    }, [_hookRenameSession, sessionId]);

    const importSession = useCallback(async () => {
        await _hookImportSession(loadSession);
    }, [_hookImportSession, loadSession]);

    const parkPlaySession = useCallback(async (targetView = 'HOME') => {
        const result = await _hookParkPlaySession({
            setIsSetup, setSetupRoute, setNavActiveView, setMusicPlaybackActive, setInitError,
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
            setIsSetup, setSetupRoute, setNavActiveView, setMusicPlaybackActive, setInitError,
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

    const navigateView = async (view) => {
        setIsForgeMenuOpen(false);
        if (view === 'HOME') {
            setStudioOpenTarget(null);
            if (isSetup) {
                await parkPlaySession('HOME');
            } else {
                setSetupRoute('home');
                setNavActiveView('HOME');
            }
            return;
        }
        if (view === 'CHAT') {
            if (!canOpenChat) return;
            if (!isSetup && latestResumableSessionId) {
                loadSession(latestResumableSessionId);
                return;
            }
            setNavActiveView('CHAT');
            return;
        }
        if (view === 'STUDIO') {
            setStudioCreationType(null);
            setStudioOpenTarget(null);
            setNavActiveView('STUDIO');
            return;
        }
        if (view === 'SETTINGS') {
            setNavActiveView('SETTINGS');
        }
    };

    const forgePick = (creationType) => {
        setIsForgeMenuOpen(false);
        setStudioOpenTarget(null);
        setStudioCreationType(creationType);
        setNavActiveView('STUDIO');
    };

    const openStudioFromHome = useCallback((target) => {
        setIsForgeMenuOpen(false);
        setStudioCreationType(null);
        setStudioOpenTarget(target);
        setNavActiveView('STUDIO');
    }, []);

    const toggleForgeMenu = (forced) => {
        if (typeof forced === 'boolean') {
            setIsForgeMenuOpen(forced);
        } else {
            setIsForgeMenuOpen((o) => !o);
        }
    };

    const shellAmbient =
        navActiveView === 'STUDIO' ? 'studio' : navActiveView === 'SETTINGS' ? 'settings' : 'home';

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
                    </div>
                                        </div>
            );
        }
        let setupInner = null;
        if (setupRoute === 'first-run') {
            setupInner = (
                <FirstRunChooser
                    apiBase={API_BASE}
                    onBrowseWorlds={() => {
                        try {
                            localStorage.setItem(LS_ET_WORLD_SELECTED, '1');
                        } catch {
                            /* ignore */
                        }
                        setSetupRoute('home');
                    }}
                    onImportComplete={handleFirstRunImportComplete}
                    loading={loading}
                />
            );
        } else if (setupRoute === 'new-run') {
            setupInner = (
                <SetupNewRun
                    apiBase={API_BASE}
                    onBack={() => setSetupRoute('home')}
                    onStart={startEngine}
                    loading={loading}
                    isDemoMode={isDemoMode}
                    worldName={worldName}
                    setWorldName={setWorldName}
                    roster={roster}
                    userChar={userChar}
                    handleUserChange={handleUserChange}
                    npcList={npcList}
                    toggleNpc={toggleNpc}
                    sessionLabel={sessionLabel}
                    setSessionLabel={setSessionLabel}
                    startChapter={startChapter}
                    setStartChapter={setStartChapter}
                    setupScene={setupScene}
                    setSetupScene={setSetupScene}
                    playMode={playMode}
                    setPlayMode={setPlayMode}
                    fontMode={fontMode}
                    setFontMode={setFontMode}
                    tokenEconomyPreset={tokenEconomyPreset}
                    setTokenEconomyPreset={setTokenEconomyPreset}
                    useInventory={useInventory}
                    setUseInventory={setUseInventory}
                    sessionSystems={sessionSystems}
                    setSessionSystems={setSessionSystems}
                    initError={initError}
                    onDismissInitError={() => setInitError('')}
                    rosterFetchFailed={rosterFetchFailed}
                />
            );
        } else if (setupRoute === 'sessions') {
            setupInner = (
                <SetupSessionsScreen
                    onBack={() => setSetupRoute('home')}
                    savedSessions={savedSessions}
                    loadSession={loadSession}
                    deleteSession={deleteSession}
                    exportSession={exportSession}
                    importSession={importSession}
                    loading={loading}
                />
            );
        } else if (setupRoute === 'worlds') {
            setupInner = (
                <SetupWorldBuilderScreen
                    onBack={() => setSetupRoute('home')}
                    apiBase={API_BASE}
                    worldName={worldName}
                    setWorldName={setWorldName}
                    onRosterRefresh={handleAuthoringSaved}
                />
            );
        } else if (setupRoute === 'hub') {
            setupInner = (
                <SetupHub
                    onNewRun={() => setSetupRoute('new-run')}
                    onSessions={() => setSetupRoute('sessions')}
                    onWorldBuilder={() => openStudioFromHome({ type: 'section', section: 'worlds' })}
                    isDemoMode={isDemoMode}
                    degradedHealthMessage={
                        health?.status === 'degraded' && !degradedHealthDismissed ? health.message : null
                    }
                    onDismissDegradedHealth={() => setDegradedHealthDismissed(true)}
                />
            );
        } else {
            setupInner = (
                <HomeScreen
                    apiBase={API_BASE}
                    savedSessions={savedSessions}
                    loadSession={loadSession}
                    launchFromHome={(overrides) => performInit(null, overrides)}
                    setSetupRoute={setSetupRoute}
                    setWorldName={setWorldName}
                    setRosterNonce={setRosterNonce}
                    isDemoMode={isDemoMode}
                    degradedHealthMessage={
                        (health?.status === 'degraded' || health?.status === 'no_backend') && !degradedHealthDismissed ? health.message : null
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
                />
            );
        }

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
                />
            ) : navActiveView === 'SETTINGS' ? (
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
            ) : (
                setupInner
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
                                        {viewMode === 'panels'
                                            ? turns.map((t, i) => {
                                                  const activeDraft = readActiveDraft(t);
                                                  const draftCount = Array.isArray(t?.drafts) ? t.drafts.length : 0;
                                                  const activeIdx = activeDraft?.idx ?? 0;
                                                  const isLatestTurn = i === turns.length - 1;
                                                  const hasDraftUi = !t?.isError && draftCount > 0 && (isLatestTurn || t?.bootstrap);
                                                  const showMessageEdit = hasDraftUi && !t?.diagnostics?.command_mode;
                                                  const isDraftBusy = draftBusyTurnIdx === i;
                                                  const messageEdit = showMessageEdit
                                                      ? {
                                                            canEditUser: !!String(t?.user_input || '').trim(),
                                                            canEditAi:
                                                                !loading && aiBlocksFromTurn(t).length > 0,
                                                            busy: loading || isDraftBusy,
                                                            userOverrideRef: latestUserPromptOverrideRef,
                                                            onRegenerateUser: regenerateLatestTurn,
                                                            draftControls: hasDraftUi && isLatestTurn ? {
                                                                current: activeIdx,
                                                                total: draftCount,
                                                                onPrev: () => selectDraftAtTurn(i, activeIdx - 1),
                                                                onNext: () => selectDraftAtTurn(i, activeIdx + 1),
                                                                onRegen: regenerateLatestTurn,
                                                            } : null,
                                                            onPatchAiPanels: (body) =>
                                                                isLatestTurn
                                                                    ? patchLatestTurn(body)
                                                                    : patchTurnAt(i, body),
                                                        }
                                                      : null;
                                                  return (
                                                      <div
                                                          key={i}
                                                          id={`et-turn-${i}`}
                                                          className={`et-turn-wrap ${flashTurnIdx === i ? 'et-turn-wrap--flash' : ''} ${isDraftBusy ? 'et-turn-wrap--draft-loading' : ''}`}
                                                      >
                                                          <MangaPage
                                                              turn={t}
                                                              idx={i}
                                                              chapterTurns={Math.max(1, Number(sessionPrefs?.chapter_turns) || 20)}
                                                              scene={scene}
                                                              portraitMap={portraitMap}
                                                              portraitUrlForSpeaker={portraitUrlForSpeaker}
                                                              userChar={userChar}
                                                              userCharLabel={userCharLabel}
                                                              chapterNames={sessionPrefs?.chapter_names}
                                                              startChapter={startChapter}
                                                              characters={characters}
                                                              isLatestTurn={isLatestTurn}
                                                              messageEdit={messageEdit}
                                                              onRewindTurn={handleRewindTurn}
                                                              onBranchTurn={handleBranchTurn}
                                                              onCopyMessage={handleCopyMessage}
                                                              onDeleteTurn={handleDeleteTurn}
                                                              personaId={personaId}
                                                              timelineDisabled={loading}
                                                          />
                                                       </div>
                                                   );
                                              })
                                            : turns.map((t, i) => {
                                                  const activeDraft = readActiveDraft(t);
                                                  const draftCount = Array.isArray(t?.drafts) ? t.drafts.length : 0;
                                                  const activeIdx = activeDraft?.idx ?? 0;
                                                  const isLatestTurn = i === turns.length - 1;
                                                  const hasDraftUi = !t?.isError && draftCount > 0 && (isLatestTurn || t?.bootstrap);
                                                  const showMessageEdit = hasDraftUi && !t?.diagnostics?.command_mode;
                                                  const isDraftBusy = draftBusyTurnIdx === i;
                                                  const messageEdit = showMessageEdit
                                                      ? {
                                                            canEditUser: !!String(t?.user_input || '').trim(),
                                                            canEditAi:
                                                                !loading && aiBlocksFromTurn(t).length > 0,
                                                            busy: loading || isDraftBusy,
                                                            userOverrideRef: latestUserPromptOverrideRef,
                                                            onRegenerateUser: regenerateLatestTurn,
                                                            draftControls: hasDraftUi && isLatestTurn ? {
                                                                current: activeIdx,
                                                                total: draftCount,
                                                                onPrev: () => selectDraftAtTurn(i, activeIdx - 1),
                                                                onNext: () => selectDraftAtTurn(i, activeIdx + 1),
                                                                onRegen: regenerateLatestTurn,
                                                            } : null,
                                                            onPatchAiPanels: (body) =>
                                                                isLatestTurn
                                                                    ? patchLatestTurn(body)
                                                                    : patchTurnAt(i, body),
                                                        }
                                                      : null;
                                                  return (
                                                      <div
                                                          key={i}
                                                          id={`et-turn-${i}`}
                                                          className={`et-turn-wrap ${flashTurnIdx === i ? 'et-turn-wrap--flash' : ''} ${isDraftBusy ? 'et-turn-wrap--draft-loading' : ''}`}
                                                      >
                                                          <RegularTurn
                                                              turn={t}
                                                              idx={i}
                                                              userChar={userChar}
                                                              userCharLabel={userCharLabel}
                                                              loading={loading}
                                                              portraitMap={portraitMap}
                                                              portraitUrlForSpeaker={portraitUrlForSpeaker}
                                                              characters={characters}
                                                              inPlay
                                                              worldPortraitUrl={worldPortraitUrl}
                                                              worldName={worldName}
                                                              chatMode={chatMode}
                                                              messageEdit={messageEdit}
                                                              onRewindTurn={handleRewindTurn}
                                                              onBranchTurn={handleBranchTurn}
                                                              onCopyMessage={handleCopyMessage}
                                                              onDeleteTurn={handleDeleteTurn}
                                                              personaId={personaId}
                                                              timelineDisabled={loading}
                                                          />
                                                       </div>
                                                   );
                                              })}
                </div>
                <div className="input-zone">
                                        {showSlashCommandMenu && (
                                            <div ref={commandMenuRef} className="et-slash-menu">
                                                <ul className="et-combobox__list et-combobox__list--up" role="listbox" aria-label="Slash commands">
                                                    {slashMenuCommands.map((cmd, i) => (
                                                        <li key={cmd.command} role="option" aria-selected={i === selectedCommandIndex}>
                                                            <GhostButton
                                                                type="button"
                                                                data-ac-index={i}
                                                                className={`et-combobox__item et-slash-menu__item ${i === selectedCommandIndex ? 'active' : ''}`}
                                                                onClick={() => selectCommand(cmd.command)}
                                                            >
                                                                <code className="et-slash-menu__cmd">{cmd.command}</code>
                                                                <span className="et-slash-menu__desc">{cmd.description}</span>
                                                                {isFullSlashHelp && cmd.syntax ? (
                                                                    <span className="et-slash-menu__syntax">{cmd.syntax}</span>
                                                                ) : null}
                                                            </GhostButton>
                                                        </li>
                                                    ))}
                                                </ul>
                                            </div>
                                        )}
                                        {input.startsWith('/') && showParamSuggestions && parameterSuggestions.length > 0 && (
                                            <div ref={paramMenuRef} className="et-slash-menu">
                                                <ul className="et-combobox__list et-combobox__list--up" role="listbox" aria-label="Command parameters">
                                                    {parameterSuggestions.map((param, i) => (
                                                        <li key={param} role="option" aria-selected={i === selectedParamIndex}>
                                                            <GhostButton
                                                                type="button"
                                                                data-ac-index={i}
                                                                className={`et-combobox__item et-slash-menu__item ${i === selectedParamIndex ? 'active' : ''}`}
                                                                onClick={() => selectParameter(param)}
                                                            >
                                                                <code className="et-slash-menu__cmd">{param}</code>
                                                                {input.trim().split(' ')[0] === '/spawn' && (
                                                                    <span className="et-slash-menu__tag">Character</span>
                                                                )}
                                                                {(input.trim().split(' ')[0] === '/damage' ||
                                                                    input.trim().split(' ')[0] === '/heal' ||
                                                                    input.trim().split(' ')[0] === '/remove' ||
                                                                    input.trim().split(' ')[0] === '/dead') && (
                                                                    <span className="et-slash-menu__tag">Target</span>
                                                                )}
                                                                {input.trim().split(' ')[0] === '/condition' && (
                                                                    <span className="et-slash-menu__tag">Status effect</span>
                                                                )}
                                                            </GhostButton>
                                                        </li>
                                                    ))}
                                                </ul>
                                            </div>
                                        )}
                                        <form className="input-form glass specular-edge" onSubmit={submitTurn}>
                                            <textarea
                                                value={input}
                                                onChange={handleInputChange}
                                                onKeyDown={handleInputKeyDown}
                                                placeholder={
                                                    input.startsWith('/')
                                                        ? 'Slash command…'
                                                        : 'Plain narration · "speech" · \'thought\' · *action*'
                                                }
                                                disabled={loading}
                                                autoFocus
                                                autoComplete="off"
                                                rows={2}
                                                className="input-field"
                                            />
                                            <PrimaryButton
                                                className="play-input-send"
                                                type="submit"
                                                disabled={loading}
                                                aria-label={loading ? 'Sending…' : 'Send message'}
                                                title={loading ? 'Sending…' : 'Send'}
                                            >
                                                <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden>
                                                    <path d="M22 2L11 13M22 2l-7 20-4-9-9-4 20-7z" strokeLinecap="round" strokeLinejoin="round" />
                                                </svg>
                                            </PrimaryButton>
                    </form>
                </div>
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
