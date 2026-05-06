import { useState, useEffect, useRef, useCallback, useMemo } from 'react';
import MangaPage from './components/MangaPage';
import PlayChatChrome from './components/play/PlayChatChrome';
import { aiBlocksFromTurn } from './utils/turnEditing.js';
import RegularTurn from './components/RegularTurn';
import { findCharacterByName } from './components/CharacterHoverTip';
import SetupHub from './setup/SetupHub';
import HomeScreen from './home/HomeScreen';
import SetupNewRun from './setup/SetupNewRun';
import SetupSessionsScreen from './setup/SetupSessionsScreen';
import SetupWorldBuilderScreen from './setup/SetupWorldBuilderScreen';
import FirstRunChooser from './setup/FirstRunChooser';
import BackendSetupModal from './components/BackendSetupModal';
import AnalystPulse from './components/AnalystPulse';
import AdvancedPanel, { loadDirectStatPref } from './components/play/AdvancedPanel';
import GlobalNavbar from './components/nav/GlobalNavbar';
import { ChatGateView, SettingsView } from './views/NavViews';
import Studio from './studio/Studio';
import GhostButton from './components/ui/GhostButton';
import PrimaryButton from './components/ui/PrimaryButton';
import { Icons } from './components/ui/Icons';

const API_BASE = 'http://127.0.0.1:8000';
const LS_PLAY_BG = 'ET_PLAY_BG_DATAURL';
const LS_ET_WORLD_SELECTED = 'et_world_selected';
const TURN_DRAFT_FIELDS = [
    'scene',
    'panels',
    'narration_text',
    'characters',
    'world_state',
    'music_mood',
    'api_status',
    'tokens',
    'turn_count',
    'event_log',
    'diagnostics',
    'chrono',
    'global_inventory',
];

/** Portrait URLs from the API are often `/api/...`; the UI runs on Vite so we must use the API origin. */
function resolveCharacterPortraitUrl(raw, apiBase, worldId) {
    const s = String(raw || '').trim();
    if (!s) return '';
    if (s.startsWith('data:')) return s;
    if (/via\.placeholder\.com|placehold\.co/i.test(s)) return '';

    const base = String(apiBase || '').replace(/\/$/, '');
    const wid = String(worldId || '').trim();
    const allowWorld = wid && wid.toLowerCase() !== 'standalone';

    const injectWorldIfPortraitApi = (urlObj) => {
        if (!allowWorld) return urlObj.toString();
        const path = urlObj.pathname || '';
        if (!path.includes('/studio/portrait')) return urlObj.toString();
        if (urlObj.searchParams.get('world_id')) return urlObj.toString();
        urlObj.searchParams.set('world_id', wid);
        return urlObj.toString();
    };

    // Absolute URLs: Studio sometimes saves full http://127.0.0.1:8000/api/studio/portrait?char_id=...
    // Without world_id those requests skip worlds/<id>/portraits — must merge query here too.
    if (/^https?:\/\//i.test(s)) {
        try {
            const u = new URL(s);
            return injectWorldIfPortraitApi(u);
        } catch {
            return s;
        }
    }

    if (s.startsWith('/')) {
        const combined = `${base}${s}`;
        try {
            const u = new URL(combined);
            return injectWorldIfPortraitApi(u);
        } catch {
            return combined;
        }
    }
    const norm = s.replace(/\\/g, '/');
    const av = /^avatars\/([^/]+)\.(png|jpe?g|webp)$/i.exec(norm);
    if (av) {
        const cid = av[1];
        if (allowWorld) {
            return `${base}/api/studio/portrait?world_id=${encodeURIComponent(wid)}&char_id=${encodeURIComponent(cid)}`;
        }
        return `${base}/api/studio/portrait?char_id=${encodeURIComponent(cid)}`;
    }
    return s;
}

function readActiveDraft(turn) {
    if (!turn || !Array.isArray(turn.drafts) || turn.drafts.length === 0) return null;
    const raw = Number(turn.active_draft_index ?? 0);
    const idx = Number.isFinite(raw) ? Math.max(0, Math.min(turn.drafts.length - 1, raw)) : 0;
    return { draft: turn.drafts[idx] || null, idx };
}

function withActiveDraftApplied(turn, activeIdx) {
    const next = { ...(turn || {}) };
    const drafts = Array.isArray(next.drafts) ? next.drafts : [];
    if (drafts.length === 0) return next;
    const idx = Math.max(0, Math.min(drafts.length - 1, Number(activeIdx ?? next.active_draft_index ?? 0) || 0));
    next.active_draft_index = idx;
    const active = drafts[idx] || {};
    TURN_DRAFT_FIELDS.forEach((k) => {
        if (Object.prototype.hasOwnProperty.call(active, k)) next[k] = active[k];
    });
    return next;
}

function normalizeTurn(turn) {
    if (!turn || typeof turn !== 'object') return turn;
    const next = { ...turn };
    if (!Array.isArray(next.drafts) || next.drafts.length === 0) {
        const hasBody = Array.isArray(next.panels) || typeof next.narration_text === 'string';
        if (!hasBody || next.isError) return next;
        const draft0 = {};
        TURN_DRAFT_FIELDS.forEach((k) => {
            if (Object.prototype.hasOwnProperty.call(next, k)) draft0[k] = next[k];
        });
        next.drafts = [draft0];
        next.active_draft_index = 0;
    }
    return withActiveDraftApplied(next, next.active_draft_index);
}

async function parseApiErrorMessage(res) {
    const t = await res.text();
    try {
        const j = JSON.parse(t);
        if (typeof j.detail === 'string') return j.detail;
        if (Array.isArray(j.detail)) return j.detail.map((x) => x.msg || JSON.stringify(x)).join(' ');
        return t || `Error ${res.status}`;
    } catch {
        return t || `Error ${res.status}`;
    }
}

function loadPlayBackground() {
    try {
        return localStorage.getItem(LS_PLAY_BG) || '';
    } catch {
        return '';
    }
}

export default function App() {
    const [isSetup, setIsSetup] = useState(false);
    const [loading, setLoading] = useState(false);
    const [isDemoMode, setIsDemoMode] = useState(false);
    const [turns, setTurns] = useState([]);
    const [characters, setCharacters] = useState([]);
    const [scene, setScene] = useState('');
    const [input, setInput] = useState('');
    const [smartBgm, setSmartBgm] = useState(true);
    const [musicMeta, setMusicMeta] = useState({});
    const [apiStatus, setApiStatus] = useState({ groq: "ACTIVE", reset_time: "" });
    const [worldConfig, setWorldConfig] = useState({});
    const [turnCount, setTurnCount] = useState(0);


    // Dynamic Roster Setup
    const [roster, setRoster] = useState([]);
    const [worldName, setWorldName] = useState('jjk');
    const [userChar, setUserChar] = useState('');
    const [npcList, setNpcList] = useState([]);
    const [startChapter, setStartChapter] = useState('');
    const [sessionLabel, setSessionLabel] = useState('');

    // Session Persistence
    const [savedSessions, setSavedSessions] = useState([]);
    const [sessionId, setSessionId] = useState(null);
    const [turnLog, setTurnLog] = useState([]);
    const [leftWingOpen, setLeftWingOpen] = useState(true);
    const [leftWingTab, setLeftWingTab] = useState('social');
    const [rightWingOpen, setRightWingOpen] = useState(true);
    const [rightWingTab, setRightWingTab] = useState('memory');
    const [eventLog, setEventLog] = useState([]);
    const [lastDiagnostics, setLastDiagnostics] = useState(null);
    /** Top-level play screen: browser-style tab, not a modal */
    const [playTopTab, setPlayTopTab] = useState('chat');
    const [directStatEdit, setDirectStatEdit] = useState(() => loadDirectStatPref());
    const [fontMode, setFontMode] = useState('neutral');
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
    const [rpStyle, setRpStyle] = useState('balanced');
    const [useInventory, setUseInventory] = useState(true);
    const [chronoState, setChronoState] = useState(null);
    const [globalInventory, setGlobalInventory] = useState([]);
    const [playBackgroundDataUrl, setPlayBackgroundDataUrl] = useState(() => loadPlayBackground());

    const [health, setHealth] = useState(null);
    const [serverUnreachable, setServerUnreachable] = useState(false);
    const [bootstrapDone, setBootstrapDone] = useState(false);
    const [initError, setInitError] = useState('');
    const [degradedHealthDismissed, setDegradedHealthDismissed] = useState(false);
    const [rosterFetchFailed, setRosterFetchFailed] = useState(false);
    const [sessionsLoaded, setSessionsLoaded] = useState(false);

    const [navActiveView, setNavActiveView] = useState('HOME');
    const [isForgeMenuOpen, setIsForgeMenuOpen] = useState(false);
    const [studioCreationType, setStudioCreationType] = useState(null);
    const [studioOpenTarget, setStudioOpenTarget] = useState(null);

    const initialHealthDoneRef = useRef(false);

    const loadHealth = useCallback(async () => {
        if (!initialHealthDoneRef.current) {
            setBootstrapDone(false);
        }
        try {
            const r = await fetch(`${API_BASE}/api/health`, { signal: AbortSignal.timeout(5000) });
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
        // Legacy first-run route retired: default to modern Home.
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
        // Collapse all legacy setup routes to Home.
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

    const patchCharacter = useCallback(async (payload) => {
        try {
            const res = await fetch(`${API_BASE}/api/context/patch_character`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify(payload),
            });
            if (!res.ok) return;
            const d = await res.json();
            if (d.characters) setCharacters(d.characters);
            if (typeof d.world_state === 'string') setWorldState(d.world_state);
        } catch {
            /* ignore */
        }
    }, []);
    // TODO: wire UI to show slash-command help (setShowCommandHelp is toggled from input handlers)
    const [, setShowCommandHelp] = useState(false);
    const [filteredCommands, setFilteredCommands] = useState([]);
    const [selectedCommandIndex, setSelectedCommandIndex] = useState(0);
    const [parameterSuggestions, setParameterSuggestions] = useState([]);
    const [selectedParamIndex, setSelectedParamIndex] = useState(0);
    const [showParamSuggestions, setShowParamSuggestions] = useState(false);


    // Audio State
    const [tracks, setTracks] = useState([]);
    const [currentTrack, setCurrentTrack] = useState('');
    const [isMuted, setIsMuted] = useState(false);
    /** BGM does not start until the user presses Play (avoids instant autoplay on session start). */
    const [musicPlaybackActive, setMusicPlaybackActive] = useState(false);
    const audioRef = useRef(null);
    const latestUserPromptOverrideRef = useRef(null);

    const scrollRef = useRef(null);
    const commandMenuRef = useRef(null);
    const paramMenuRef = useRef(null);
    const flashTurnTimerRef = useRef(null);
    const [worldState, setWorldState] = useState('');
    const [flashTurnIdx, setFlashTurnIdx] = useState(null);
    const [draftBusyTurnIdx, setDraftBusyTurnIdx] = useState(null);

    useEffect(() => {
        if (!input.startsWith('/') || filteredCommands.length === 0) return;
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

    // Available slash commands
    const slashCommands = [
        { command: '/spawn', description: 'Spawn a character', syntax: '/spawn "CharacterName"' },
        { command: '/damage', description: 'Deal damage to character', syntax: '/damage amount character' },
        { command: '/heal', description: 'Heal a character', syntax: '/heal amount character' },
        { command: '/condition', description: 'Apply status effect', syntax: '/condition "effect" duration character' },
        { command: '/remove', description: 'Remove character from scene', syntax: '/remove character' },
        { command: '/dead', description: 'Remove character from scene', syntax: '/dead character' },
        { command: '/good', description: 'Save last narration as preferred style (this world)', syntax: '/good optional note' },
        { command: '/bad', description: 'Flag last narration as unwanted pattern', syntax: '/bad optional note' },
        { command: '/give', description: 'Add item to a character’s runtime inventory', syntax: '/give "Character Name" "Item name"' },
        { command: '/take', description: 'Remove item stack (by id or name) from a character', syntax: '/take "Character Name" item_id_or_name' },
        { command: '/inv', description: 'List inventories (all in scene, or one character)', syntax: '/inv  or  /inv CharacterName' },
        { command: '/ginv', description: 'List global inventory', syntax: '/ginv' },
        { command: '/gadd', description: 'Add item to global inventory', syntax: '/gadd "Item name"' },
        { command: '/guse', description: 'Use/remove one global item', syntax: '/guse "Item name"' },
    ];

    // Handle input changes with autocomplete
    const handleInputChange = (e) => {
        const value = e.target.value;
        setInput(value);
        
        if (value.startsWith('/')) {
            const parts = value.trim().split(' ');
            const command = parts[0].toLowerCase();
            
            // Check if we're typing the main command
            if (parts.length === 1) {
                const filtered = slashCommands.filter(cmd => 
                    cmd.command.toLowerCase().startsWith(command)
                );
                setFilteredCommands(filtered);
                setSelectedCommandIndex(0);
                setShowCommandHelp(true);
                setShowParamSuggestions(false);
            } 
            // Check if we're typing parameters
            else if (parts.length >= 2) {
                setShowCommandHelp(false);
                const currentParam = parts[parts.length - 1].toLowerCase();
                
                if (command === '/spawn') {
                    // Show available characters for spawn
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
                    // Show current characters in scene for damage/heal/remove/dead
                    const currentChars = characters.map(char => char.name);
                    const filteredChars = currentChars.filter(name => 
                        name.toLowerCase().includes(currentParam)
                    );
                    setParameterSuggestions(filteredChars);
                    setShowParamSuggestions(true);
                }
                else if (command === '/condition') {
                    // Show status effects for condition command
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
        } else {
            setFilteredCommands([]);
            setShowCommandHelp(false);
            setShowParamSuggestions(false);
        }
    };

    const handleInputKeyDown = (e) => {
        if (e.key === 'Enter' && !e.shiftKey) {
            e.preventDefault();
            if (loading) return;
            const form = e.currentTarget.closest('form');
            if (form && input.trim()) form.requestSubmit();
            return;
        }
        handleKeyDown(e);
    };

    // Handle keyboard navigation for autocomplete
    const handleKeyDown = (e) => {
        if (!input.startsWith('/')) return;
        
        const parts = input.trim().split(' ');
        
        if (parts.length === 1 && filteredCommands.length > 0) {
            // Command selection
            if (e.key === 'ArrowDown') {
                e.preventDefault();
                setSelectedCommandIndex(prev => (prev + 1) % filteredCommands.length);
            } else if (e.key === 'ArrowUp') {
                e.preventDefault();
                setSelectedCommandIndex(prev => (prev - 1 + filteredCommands.length) % filteredCommands.length);
            } else if (e.key === 'Tab') {
                e.preventDefault();
                if (filteredCommands[selectedCommandIndex]) {
                    setInput(filteredCommands[selectedCommandIndex].command + ' ');
                }
            } else if (e.key === 'Escape') {
                setShowCommandHelp(false);
                setFilteredCommands([]);
            }
        } 
        else if (parts.length >= 2 && showParamSuggestions && parameterSuggestions.length > 0) {
            // Parameter selection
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

    // Select command from autocomplete
    const selectCommand = (command) => {
        setInput(command + ' ');
        setShowCommandHelp(false);
        setFilteredCommands([]);
    };

    // Select parameter from suggestions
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
        document.body.setAttribute('data-font-mode', fontMode);
    }, [fontMode]);

    // ══ Sync sessionId to localStorage whenever it changes ══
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
            if (!worldName.trim()) {
                setRoster([]);
                setRosterFetchFailed(false);
                        setIsDemoMode(false);
                setUserChar('');
                return;
            }
            const applyRoster = (names, demo) => {
                if (demo) setIsDemoMode(true);
                else setIsDemoMode(false);
                setRoster(names);
                if (names.length > 0) {
                    setUserChar((u) => u || names[0].toLowerCase());
                } else {
                    setUserChar('');
                }
            };
            try {
                const res = await fetch(`${API_BASE}/api/roster?world=${encodeURIComponent(worldName)}`, {
                    signal: AbortSignal.timeout(8000),
                });
                const data = await res.json().catch(() => ({}));
                const names = Array.isArray(data.roster) ? data.roster : [];
                if (res.ok && names.length > 0) {
                    setRosterFetchFailed(false);
                    applyRoster(names, false);
                    return;
                }
                if (worldName.trim().toLowerCase() === 'jjk') {
                    setRosterFetchFailed(!res.ok);
                    const demoRoster = ['Choso', 'Suguru Geto', 'Mahito'];
                    applyRoster(demoRoster, true);
                    return;
                }
                setRosterFetchFailed(!res.ok);
                applyRoster([], false);
            } catch {
                if (worldName.trim().toLowerCase() === 'jjk') {
                    setRosterFetchFailed(true);
                    applyRoster(['Choso', 'Suguru Geto', 'Mahito'], true);
                } else {
                    setRosterFetchFailed(true);
                    applyRoster([], false);
                }
            }
        };
        fetchRoster();
    }, [worldName, rosterNonce]);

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
        if (isSetup) {
            const poll = setInterval(() => {
                fetch(`${API_BASE}/api/api_status`)
                    .then(res => res.json())
                    .then(data => setApiStatus(data))
                    .catch(() => setApiStatus({ groq: "OFFLINE", reset_time: "" }));
            }, 3000);
            return () => clearInterval(poll);
        }
    }, [isSetup]);

    const performInit = async (e, overrides = {}) => {
        if (e?.preventDefault) e.preventDefault();
        setInitError('');
        const skipRosterCheck = Boolean(overrides.skipRosterCheck);
        const w = (overrides.world ?? worldName).trim().toLowerCase();
        const finalScene = (overrides.scene ?? setupScene).trim() || 'Open scene';
        const ucRaw = (overrides.user_character ?? userChar).trim().toLowerCase();
        const npcs = overrides.characters !== undefined ? overrides.characters : npcList;

        if (!skipRosterCheck) {
            if (!w) {
                setInitError('Enter a world id before starting.');
                return;
            }
            if (!roster.length) {
                setInitError('This world has no characters yet. Add one before starting.');
                return;
            }
            if (!ucRaw) {
                setInitError('Choose who you play as.');
                return;
            }
        } else if (!ucRaw) {
            setInitError('Could not determine which character you play. Try importing again.');
            return;
        }

        setLoading(true);
        let entered = false;
        try {
            const res = await fetch(`${API_BASE}/api/init`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({
                    world: w,
                    mode: playMode || 'api',
                    characters: npcs,
                    user_character: ucRaw,
                    scene: finalScene,
                    session_label:
                        overrides.session_label !== undefined ? overrides.session_label : sessionLabel || null,
                    token_economy_preset:
                        tokenEconomyPreset && tokenEconomyPreset !== 'off'
                            ? tokenEconomyPreset
                            : null,
                    rp_style: rpStyle,
                    use_inventory: useInventory,
                    ...(overrides.persona_only ? { persona_only: true } : {}),
                    ...(overrides.persona_id ? { persona_id: overrides.persona_id } : {}),
                    ...(overrides.chat_mode ? { chat_mode: overrides.chat_mode } : {}),
                    ...(overrides.target_character_id
                        ? { target_character_id: overrides.target_character_id }
                        : {}),
                    ...(overrides.target_world_id ? { target_world_id: overrides.target_world_id } : {}),
                    ...(overrides.standalone ? { standalone: true } : {}),
                }),
                signal: AbortSignal.timeout(120000),
            });
            if (res.ok) {
                const d = await res.json();
                if (d.characters) setCharacters(d.characters);
                if (d.config) setWorldConfig(d.config);
                if (d.turn_count !== undefined) setTurnCount(d.turn_count);
                if (typeof d.world_state === 'string') setWorldState(d.world_state);
                else setWorldState('');
                setChronoState(d.chrono || null);
                setGlobalInventory(Array.isArray(d.global_inventory) ? d.global_inventory : []);
                setWorldName(w);
                setUserChar(ucRaw);
                setNavActiveView('CHAT');
                entered = true;
            } else {
                const msg = await parseApiErrorMessage(res);
                if (res.status === 404) {
                    setInitError(`World '${w}' wasn't found. Check the name or create a new world.`);
                } else if (res.status >= 500) {
                    setInitError('Something went wrong on startup. Try again or check the server.');
                } else {
                    setInitError(msg || "Couldn't start — check your world name and try again.");
                }
            }
        } catch {
            setInitError("Couldn't reach the backend. Is the server running?");
        } finally {
            setLoading(false);
            if (entered) {
                try {
                    localStorage.setItem(LS_ET_WORLD_SELECTED, '1');
                } catch {
                    /* ignore */
                }
        setScene(finalScene);
        setIsSetup(true);
                setSetupRoute('home');
        setTurnLog([]);
        setEventLog([]);
        setSessionId(null);
                localStorage.removeItem('ELEPHANTTAVERN_SESSION_ID');
                setMusicPlaybackActive(false);
            }
        }
    };

    const startEngine = (e) => performInit(e, {});

    const handleFirstRunImportComplete = async (payload) => {
        const { world, char_id, character } = payload;
        const scene =
            (character?.scenario && String(character.scenario).trim()) || 'Open scene';
        const uc = String(char_id || character?.name || 'character')
            .trim()
            .toLowerCase();
        setWorldName(world);
        setUserChar(uc);
        setSetupScene(scene);
        setNpcList([]);
        setPlayMode('api');
        setRosterNonce((n) => n + 1);
        await performInit(null, {
            world,
            user_character: uc,
            scene,
            characters: [],
            skipRosterCheck: true,
        });
    };

    const submitTurn = async (e) => {
        e.preventDefault();
        if (!input.trim()) return;
        const cur = input;
        const hadSessionId = Boolean(sessionId);
        setInput('');
        setLoading(true);
        try {
            const res = await fetch(`${API_BASE}/api/turn`, {
                method: 'POST', headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ user_input: cur }),
                signal: AbortSignal.timeout(180000),
            });
            const data = await res.json();
            if (data.error) { setTurns(prev => [...prev, { isError: true, text: data.error }]); }
            else {
                const normalizedTurn = normalizeTurn(data);
                if (data.chrono) setChronoState(data.chrono);
                if (Array.isArray(data.global_inventory)) setGlobalInventory(data.global_inventory);
                // Check if this was a command execution
                const isCommand = cur.startsWith('/');
                if (!normalizedTurn.user_input && !isCommand) normalizedTurn.user_input = cur;
                setTurns(prev => [...prev, normalizedTurn]);
                if (data.diagnostics) setLastDiagnostics(data.diagnostics);
                if (data.characters) setCharacters(data.characters);
                if (data.scene) setScene(data.scene);
                if (data.turn_count !== undefined) setTurnCount(data.turn_count);
                if (data.session_id) {
                    setSessionId(data.session_id);
                    if (!hadSessionId) {
                        // First autosave just created this run's session row; refresh Home recents/navbar resume source.
                        fetch(`${API_BASE}/api/sessions`)
                            .then((r) => r.json())
                            .then((d) => setSavedSessions(d.sessions || []))
                            .catch(() => {});
                    }
                }
                if (data.event_log) setEventLog(data.event_log);
                if (typeof data.world_state === 'string') setWorldState(data.world_state);

                // Append to local turn log for history search
                setTurnLog(prev => [...prev, {
                    turn: data.turn_count || prev.length,
                    user_input: isCommand ? null : cur,
                    panels: data.panels || [],
                    scene: data.scene || scene,
                    timestamp: new Date().toISOString()
                }]);

                // Clear autocomplete state after command execution
                if (isCommand) {
                    setShowCommandHelp(false);
                    setFilteredCommands([]);
                    setShowParamSuggestions(false);
                    setParameterSuggestions([]);
                }


                // Smart Music Logic (never forces playback unless user already started music)
                if (smartBgm && musicPlaybackActive && data.music_mood) {
                    const mood = data.music_mood.toLowerCase();
                    let bestTrack = null;
                    let bestScore = -1;

                    Object.entries(musicMeta).forEach(([track, tags]) => {
                        const score = tags.filter(tag => mood.includes(tag.toLowerCase())).length;
                        if (score > bestScore) {
                            bestScore = score;
                            bestTrack = track;
                        }
                    });

                    if (bestTrack && bestTrack !== currentTrack && bestScore > 0) {
                        setCurrentTrack(bestTrack);
                    }
                }
            }
        } catch (_err) {
            setTurns(prev => [...prev, {
                isError: true,
                text: "Neural Link Lost! Please check if your engine backend is running (npm start)."
            }]);
        } finally {
        setLoading(false);
        }
    };

    const patchTurnByTurnNumber = useCallback((updatedTurn) => {
        const normalized = normalizeTurn(updatedTurn);
        const targetTurnNo = Number(updatedTurn?.turn);
        setTurns((prev) => {
            let targetIdx = -1;
            if (Number.isFinite(targetTurnNo)) {
                targetIdx = prev.findIndex((t) => Number(t?.turn) === targetTurnNo);
            }
            if (targetIdx < 0) targetIdx = prev.length - 1;
            if (targetIdx < 0) return prev;
            const out = [...prev];
            out[targetIdx] = { ...out[targetIdx], ...normalized };
            return out;
        });
        setTurnLog((prev) => {
            if (!Number.isFinite(targetTurnNo)) return prev;
            return prev.map((entry) =>
                Number(entry?.turn) === targetTurnNo
                    ? {
                          ...entry,
                          ...normalized,
                      }
                    : entry,
            );
        });
        if (normalized.diagnostics) setLastDiagnostics(normalized.diagnostics);
        if (normalized.characters) setCharacters(normalized.characters);
        if (normalized.scene) setScene(normalized.scene);
        if (normalized.turn_count !== undefined) setTurnCount(normalized.turn_count);
        if (normalized.session_id) setSessionId(normalized.session_id);
        if (Array.isArray(normalized.event_log)) setEventLog(normalized.event_log);
        if (typeof normalized.world_state === 'string') setWorldState(normalized.world_state);
        if (normalized.chrono) setChronoState(normalized.chrono);
        if (Array.isArray(normalized.global_inventory)) setGlobalInventory(normalized.global_inventory);
    }, []);

    const regenerateLatestTurn = useCallback(
        async (opts = {}) => {
            if (loading) return;
            const latestIdx = turns.length - 1;
            if (latestIdx < 0) return;
            const payload = {};
            const explicit = opts?.user_input;
            const fromRef = latestUserPromptOverrideRef.current;
            if (explicit !== undefined && explicit !== null) {
                const s = String(explicit).trim();
                if (s) payload.user_input = s;
            } else if (fromRef != null && String(fromRef).trim() !== '') {
                payload.user_input = String(fromRef).trim();
            }
            setDraftBusyTurnIdx(latestIdx);
            try {
                const res = await fetch(`${API_BASE}/api/turn/regenerate`, {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify(payload),
                    signal: AbortSignal.timeout(180000),
                });
                const data = await res.json().catch(() => ({}));
                if (!res.ok || data.error) return;
                patchTurnByTurnNumber(data);
            } catch {
                /* regen failed */
            } finally {
                setDraftBusyTurnIdx(null);
            }
        },
        [loading, turns.length, patchTurnByTurnNumber],
    );

    const patchLatestTurn = useCallback(
        async (patchBody) => {
            if (loading) return;
            const latestIdx = turns.length - 1;
            if (latestIdx < 0) return;
            setDraftBusyTurnIdx(latestIdx);
            try {
                const res = await fetch(`${API_BASE}/api/turn/patch_latest`, {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify(patchBody),
                    signal: AbortSignal.timeout(120000),
                });
                const data = await res.json().catch(() => ({}));
                if (!res.ok || data.error) return;
                patchTurnByTurnNumber(data);
            } catch {
                /* patch failed */
            } finally {
                setDraftBusyTurnIdx(null);
            }
        },
        [loading, turns.length, patchTurnByTurnNumber],
    );

    const selectDraftAtTurn = useCallback(
        async (turnIdx, draftIdx) => {
            if (turnIdx < 0) return;
            setTurns((prev) => {
                const target = prev[turnIdx];
                if (!target || !Array.isArray(target.drafts) || target.drafts.length === 0) return prev;
                const out = [...prev];
                out[turnIdx] = withActiveDraftApplied(target, draftIdx);
                return out;
            });
            const latestIdx = turns.length - 1;
            if (turnIdx !== latestIdx) return;
            setDraftBusyTurnIdx(turnIdx);
            try {
                const res = await fetch(`${API_BASE}/api/turn/draft/select`, {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ draft_index: draftIdx }),
                    signal: AbortSignal.timeout(30000),
                });
                const data = await res.json().catch(() => ({}));
                if (!res.ok || data.error) return;
                patchTurnByTurnNumber(data);
            } catch {
                /* draft select sync failed */
            } finally {
                setDraftBusyTurnIdx(null);
            }
        },
        [turns.length, patchTurnByTurnNumber],
    );

    const portraitMap = useMemo(() => {
        const m = {};
        for (const c of characters || []) {
            const raw = c?.portrait;
            if (!raw) continue;
            const url = resolveCharacterPortraitUrl(raw, API_BASE, worldName);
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
            const u = resolveCharacterPortraitUrl(raw, API_BASE, worldName);
            return u && String(u).trim() ? u : null;
        },
        [portraitMap, characters, worldName],
    );

    const worldPortraitUrl = worldName
        ? `${API_BASE}/api/studio/world/cover?world_id=${encodeURIComponent(String(worldName).trim())}`
        : '';

    // Fetch saved sessions on mount
    useEffect(() => {
        fetch(`${API_BASE}/api/sessions`)
            .then((res) => res.json())
            .then((data) => setSavedSessions(data.sessions || []))
            .catch(() => {})
            .finally(() => setSessionsLoaded(true));
    }, []);

    const loadSession = async (sid) => {
        setLoading(true);
        try {
            const res = await fetch(`${API_BASE}/api/load`, {
                method: 'POST', headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ session_id: sid }),
                signal: AbortSignal.timeout(120000),
            });
            const data = await res.json();
            if (data.status === 'loaded') {
                try {
                    localStorage.setItem(LS_ET_WORLD_SELECTED, '1');
                } catch {
                    /* ignore */
                }
                setCharacters(data.characters || []);
                setScene(data.scene || '');
                setTurnCount(data.turn_count || 0);
                setSessionId(sid);
                setTurnLog(data.turn_log || []);
                setWorldState(typeof data.world_state === 'string' ? data.world_state : '');
                if (Array.isArray(data.event_log)) setEventLog(data.event_log);
                if (data.chrono) setChronoState(data.chrono);
                if (Array.isArray(data.global_inventory)) setGlobalInventory(data.global_inventory);
                if (data.config) setWorldConfig(data.config);
                setWorldName(data.metadata?.world || 'jjk');
                setUserChar(data.metadata?.user_character || '');
                setSessionLabel(data.metadata?.label || '');
                // Reconstruct turns from turn_log for panel rendering
                const reconstructed = (data.turn_log || []).map((entry) =>
                    normalizeTurn({
                        ...entry,
                        user_input: entry.user_input,
                    }),
                );
                setTurns(reconstructed);
                setIsSetup(true);
                setNavActiveView('CHAT');
                setMusicPlaybackActive(false);
            }
        } catch {
            /* session load failed */
        } finally {
        setLoading(false);
        }
    };

    const refetchSessions = useCallback(async () => {
        try {
            const res = await fetch(`${API_BASE}/api/sessions`);
            if (!res.ok) return;
            const data = await res.json();
            setSavedSessions(data.sessions || []);
        } catch {
            /* ignore */
        }
    }, []);

    const renameSession = async (sid, label) => {
        const trimmed = String(label ?? '').trim();
        try {
            const res = await fetch(`${API_BASE}/api/sessions/${encodeURIComponent(sid)}`, {
                method: 'PATCH',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ label: trimmed }),
            });
            if (!res.ok) return false;
            await refetchSessions();
            if (sid === sessionId) {
                setSessionLabel(trimmed);
            }
            return true;
        } catch {
            return false;
        }
    };

    const deleteSession = async (sid) => {
        try {
            await fetch(`${API_BASE}/api/sessions/${sid}`, { method: 'DELETE' });
            setSavedSessions(prev => prev.filter(s => s.session_id !== sid));
            if (sid === sessionId) {
                localStorage.removeItem('ELEPHANTTAVERN_SESSION_ID');
            }
        } catch {
            /* delete failed */
        }
    };

    // ══ EXPORT / IMPORT ══════════════════════════════════════
    const exportSession = async (sid) => {
        const targetSid = sid || sessionId;
        if (!targetSid) return;
        try {
            const res = await fetch(`${API_BASE}/api/export/${targetSid}`);
            const data = await res.json();
            const blob = new Blob([JSON.stringify(data, null, 2)], { type: 'application/json' });
            const url = URL.createObjectURL(blob);
            const a = document.createElement('a');
            a.href = url;
            a.download = `${targetSid}.json`;
            document.body.appendChild(a);
            a.click();
            document.body.removeChild(a);
            URL.revokeObjectURL(url);
        } catch {
            /* export failed */
        }
    };

    const importSession = async () => {
        const fileInput = document.createElement('input');
        fileInput.type = 'file';
        fileInput.accept = '.json';
        fileInput.onchange = async (e) => {
            const file = e.target.files[0];
            if (!file) return;
            try {
                const text = await file.text();
                const sessionData = JSON.parse(text);
                const res = await fetch(`${API_BASE}/api/import`, {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ session_data: sessionData }),
                });
                const result = await res.json();
                if (result.session_id) {
                    // Refresh session list and load the imported session
                    const listRes = await fetch(`${API_BASE}/api/sessions`);
                    const listData = await listRes.json();
                    setSavedSessions(listData.sessions || []);
                    loadSession(result.session_id);
                }
            } catch {
                /* import failed */
            }
        };
        fileInput.click();
    };

    // ══ NEW SIMULATION (clear localStorage and return to setup) ══
    const newSimulation = async (targetView = 'HOME') => {
        try {
            await fetch(`${API_BASE}/api/reset`, { method: 'POST' });
        } catch {}
        localStorage.removeItem('ELEPHANTTAVERN_SESSION_ID');
        setIsSetup(false);
        setMusicPlaybackActive(false);
        setTurns([]);
        setCharacters([]);
        setScene('');
        setTurnLog([]);
        setEventLog([]);
        setSessionId(null);
        setTurnCount(0);
        setInitError('');
        setSetupRoute('home');
        setNavActiveView(targetView);
        fetch(`${API_BASE}/api/sessions`)
            .then(res => res.json())
            .then(data => setSavedSessions(data.sessions || []))
            .catch(() => {});
    };

    const requestNewChat = () => {
        if (window.confirm('Start over? This clears the current session and returns to setup.')) {
            newSimulation();
        }
    };

    // ══ SYNC PROGRESSION ══
    const syncProgression = async () => {
        try {
            const res = await fetch(`${API_BASE}/api/sync_progression`, { method: 'POST' });
            const data = await res.json();
            return data;
        } catch {
            /* progression sync failed */
        }
    };

    useEffect(() => {
        if (health?.status !== 'degraded') {
            setDegradedHealthDismissed(false);
        }
    }, [health?.status]);

    const showGlobalNav = bootstrapDone && !serverUnreachable && Boolean(health?.has_any_backend);
    const hasResumableChat = savedSessions.some((s) => Boolean(s?.session_id));
    const canOpenChat = isSetup || hasResumableChat;
    const latestResumableSessionId =
        savedSessions.find((s) => Boolean(s?.session_id))?.session_id || null;

    const navigateView = (view) => {
        setIsForgeMenuOpen(false);
        if (view === 'HOME') {
            setStudioOpenTarget(null);
            if (isSetup) {
                newSimulation();
            } else {
                setSetupRoute('home');
            }
            setNavActiveView('HOME');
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
                        <h1 className="setup-screen-title">Can't reach the server</h1>
                        <p>
                            Start the API from the project folder, then retry. Usually:{' '}
                            <code className="et-backend-gate__code">npm start</code>
                        </p>
                        <PrimaryButton type="button" className="setup-btn" onClick={() => loadHealth()}>
                            Retry
                        </PrimaryButton>
                    </div>
                                        </div>
            );
        }
        if (health && !health.has_any_backend) {
            return (
                <div className="app-shell app-shell--setup" data-ambient="home">
                    <BackendSetupModal apiBase={API_BASE} onContinue={loadHealth} />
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
                    rpStyle={rpStyle}
                    setRpStyle={setRpStyle}
                    useInventory={useInventory}
                    setUseInventory={setUseInventory}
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
                        health?.status === 'degraded' && !degradedHealthDismissed ? health.message : null
                    }
                    onDismissDegradedHealth={() => setDegradedHealthDismissed(true)}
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
                    onStudioOpenSection={(section) => openStudioFromHome({ type: 'section', section })}
                    onStudioForgeWorld={() => forgePick('world')}
                    onStudioForgeCharacter={() => forgePick('character')}
                    onStudioForgePersona={() => forgePick('persona')}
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
                    fontMode={fontMode}
                    setFontMode={setFontMode}
                    playMode={playMode}
                    directStatEdit={directStatEdit}
                    setDirectStatEdit={setDirectStatEdit}
                    worldName={worldName}
                    chronoState={chronoState}
                    globalInventory={globalInventory}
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
                    key={`${navActiveView}-${setupRoute}`}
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
        >
            {/* Ambient image only on chat — Studio/Settings use their own surfaces */}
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
                        fontMode={fontMode}
                        setFontMode={setFontMode}
                        playMode={playMode}
                        directStatEdit={directStatEdit}
                        setDirectStatEdit={setDirectStatEdit}
                        worldName={worldName}
                        chronoState={chronoState}
                        globalInventory={globalInventory}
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
                            onMemoryHoverEngineTurn={jumpToEngineTurn}
                            savedSessions={savedSessions}
                            loadSession={loadSession}
                            deleteSession={deleteSession}
                            chronoState={chronoState}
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
                                                <AnalystPulse active centered />
                                            </div>
                                        )}
                                        {viewMode === 'panels'
                                            ? turns.map((t, i) => {
                                                  const activeDraft = readActiveDraft(t);
                                                  const draftCount = Array.isArray(t?.drafts) ? t.drafts.length : 0;
                                                  const activeIdx = activeDraft?.idx ?? 0;
                                                  const isLatestTurn = i === turns.length - 1;
                                                  const hasDraftUi = !t?.isError && draftCount > 0 && isLatestTurn;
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
                                                            onPatchAiPanels: patchLatestTurn,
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
                                                              scene={scene}
                                                              portraitMap={portraitMap}
                                                              portraitUrlForSpeaker={portraitUrlForSpeaker}
                                                              userChar={userChar}
                                                              startChapter={startChapter}
                                                              characters={characters}
                                                              isLatestTurn={isLatestTurn}
                                                              messageEdit={messageEdit}
                                                          />
                                                          {hasDraftUi ? (
                                                              <div className="et-draft-bar" aria-label="Draft controls">
                                                                  <GhostButton
                                                                      type="button"
                                                                      className="et-draft-btn et-draft-btn--icon"
                                                                      onClick={() => selectDraftAtTurn(i, activeIdx - 1)}
                                                                      disabled={isDraftBusy || activeIdx <= 0}
                                                                      aria-label="Previous draft"
                                                                  >
                                                                      <Icons.ChevronLeft className="et-draft-icon" aria-hidden />
                                                                  </GhostButton>
                                                                  <span className="et-draft-counter" aria-live="polite">
                                                                      <span className="et-draft-counter-visually-muted">
                                                                          {activeIdx + 1}
                                                                      </span>
                                                                      <span className="et-draft-counter-sep" aria-hidden>
                                                                          /
                                                                      </span>
                                                                      <span className="et-draft-counter-visually-muted">
                                                                          {draftCount}
                                                                      </span>
                                                                  </span>
                                                                  <GhostButton
                                                                      type="button"
                                                                      className="et-draft-btn et-draft-btn--icon"
                                                                      onClick={() => selectDraftAtTurn(i, activeIdx + 1)}
                                                                      disabled={isDraftBusy || activeIdx >= draftCount - 1}
                                                                      aria-label="Next draft"
                                                                  >
                                                                      <Icons.ChevronRight className="et-draft-icon" aria-hidden />
                                                                  </GhostButton>
                                                                  {isLatestTurn ? (
                                                                      <GhostButton
                                                                          type="button"
                                                                          className="et-draft-btn et-draft-btn--icon et-draft-regen"
                                                                          onClick={regenerateLatestTurn}
                                                                          disabled={loading || isDraftBusy}
                                                                          aria-label={
                                                                              isDraftBusy
                                                                                  ? 'Regenerating response'
                                                                                  : 'Regenerate response'
                                                                          }
                                                                      >
                                                                          <Icons.RegenerateLoop
                                                                              className={`et-draft-icon${isDraftBusy ? ' et-draft-icon--spin' : ''}`}
                                                                              aria-hidden
                                                                          />
                                                                      </GhostButton>
                                                                  ) : null}
                                                              </div>
                                                          ) : null}
                                                      </div>
                                                  );
                                              })
                                            : turns.map((t, i) => {
                                                  const activeDraft = readActiveDraft(t);
                                                  const draftCount = Array.isArray(t?.drafts) ? t.drafts.length : 0;
                                                  const activeIdx = activeDraft?.idx ?? 0;
                                                  const isLatestTurn = i === turns.length - 1;
                                                  const hasDraftUi = !t?.isError && draftCount > 0 && isLatestTurn;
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
                                                            onPatchAiPanels: patchLatestTurn,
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
                                                              isLatest={i === turns.length - 1}
                                                              loading={loading}
                                                              portraitMap={portraitMap}
                                                              portraitUrlForSpeaker={portraitUrlForSpeaker}
                                                              characters={characters}
                                                              inPlay
                                                              worldPortraitUrl={worldPortraitUrl}
                                                              worldName={worldName}
                                                              messageEdit={messageEdit}
                                                          />
                                                          {hasDraftUi ? (
                                                              <div className="et-draft-bar" aria-label="Draft controls">
                                                                  <GhostButton
                                                                      type="button"
                                                                      className="et-draft-btn et-draft-btn--icon"
                                                                      onClick={() => selectDraftAtTurn(i, activeIdx - 1)}
                                                                      disabled={isDraftBusy || activeIdx <= 0}
                                                                      aria-label="Previous draft"
                                                                  >
                                                                      <Icons.ChevronLeft className="et-draft-icon" aria-hidden />
                                                                  </GhostButton>
                                                                  <span className="et-draft-counter" aria-live="polite">
                                                                      <span className="et-draft-counter-visually-muted">
                                                                          {activeIdx + 1}
                                                                      </span>
                                                                      <span className="et-draft-counter-sep" aria-hidden>
                                                                          /
                                                                      </span>
                                                                      <span className="et-draft-counter-visually-muted">
                                                                          {draftCount}
                                                                      </span>
                                                                  </span>
                                                                  <GhostButton
                                                                      type="button"
                                                                      className="et-draft-btn et-draft-btn--icon"
                                                                      onClick={() => selectDraftAtTurn(i, activeIdx + 1)}
                                                                      disabled={isDraftBusy || activeIdx >= draftCount - 1}
                                                                      aria-label="Next draft"
                                                                  >
                                                                      <Icons.ChevronRight className="et-draft-icon" aria-hidden />
                                                                  </GhostButton>
                                                                  {isLatestTurn ? (
                                                                      <GhostButton
                                                                          type="button"
                                                                          className="et-draft-btn et-draft-btn--icon et-draft-regen"
                                                                          onClick={regenerateLatestTurn}
                                                                          disabled={loading || isDraftBusy}
                                                                          aria-label={
                                                                              isDraftBusy
                                                                                  ? 'Regenerating response'
                                                                                  : 'Regenerate response'
                                                                          }
                                                                      >
                                                                          <Icons.RegenerateLoop
                                                                              className={`et-draft-icon${isDraftBusy ? ' et-draft-icon--spin' : ''}`}
                                                                              aria-hidden
                                                                          />
                                                                      </GhostButton>
                                                                  ) : null}
                                                              </div>
                                                          ) : null}
                                                      </div>
                                                  );
                                              })}
                                        {turns.length > 0 && loading && (
                                            <div className="play-loading-overlay" aria-live="polite">
                                                <AnalystPulse active centered />
                        </div>
                    )}
                </div>
                <div className="input-zone">
                                        {input.startsWith('/') && filteredCommands.length > 0 && (
                                            <div ref={commandMenuRef} className="command-autocomplete">
                                                {filteredCommands.map((cmd, i) => (
                                                    <div
                                                        key={cmd.command}
                                                        data-ac-index={i}
                                                        className={`command-autocomplete-item ${i === selectedCommandIndex ? 'selected' : ''}`}
                                                        onClick={() => selectCommand(cmd.command)}
                                                    >
                                                        <code>{cmd.command}</code>
                                                        <span>{cmd.description}</span>
                                                    </div>
                                                ))}
                                            </div>
                                        )}
                                        {input.startsWith('/') && showParamSuggestions && parameterSuggestions.length > 0 && (
                                            <div ref={paramMenuRef} className="parameter-autocomplete">
                                                {parameterSuggestions.map((param, i) => (
                                                    <div
                                                        key={param}
                                                        data-ac-index={i}
                                                        className={`parameter-autocomplete-item ${i === selectedParamIndex ? 'selected' : ''}`}
                                                        onClick={() => selectParameter(param)}
                                                    >
                                                        <code>{param}</code>
                                                        {input.trim().split(' ')[0] === '/spawn' && <span className="param-type">Character</span>}
                                                        {(input.trim().split(' ')[0] === '/damage' ||
                                                            input.trim().split(' ')[0] === '/heal' ||
                                                            input.trim().split(' ')[0] === '/remove' ||
                                                            input.trim().split(' ')[0] === '/dead') && <span className="param-type">Target</span>}
                                                        {input.trim().split(' ')[0] === '/condition' && (
                                                            <span className="param-type">Status Effect</span>
                                                        )}
                                                    </div>
                                                ))}
                                            </div>
                                        )}
                                        <form className="input-form glass specular-edge" onSubmit={submitTurn}>
                                            <textarea
                                                value={input}
                                                onChange={handleInputChange}
                                                onKeyDown={handleInputKeyDown}
                                                placeholder={
                                                    input.startsWith('/')
                                                        ? 'Enter slash command...'
                                                        : 'Declare your action… (Shift+Enter new line)'
                                                }
                                                disabled={loading}
                                                autoFocus
                                                autoComplete="off"
                                                rows={2}
                                                className={`input-field ${input.startsWith('/') ? 'command-input' : ''}`}
                                                title="Enter sends. Shift+Enter adds a new line."
                                            />
                                            <PrimaryButton
                                                className="input-btn play-input-send"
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
                            fontMode={fontMode}
                            setFontMode={setFontMode}
                            playMode={playMode}
                            directStatEdit={directStatEdit}
                            setDirectStatEdit={setDirectStatEdit}
                            worldName={worldName}
                            chronoState={chronoState}
                            globalInventory={globalInventory}
                        />
                    </div>
                </div>
            </div>
            )}
        </div>
    );
}
