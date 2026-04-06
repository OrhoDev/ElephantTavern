import { useState, useEffect, useRef, useCallback, useMemo } from 'react';
import MangaPage from './components/MangaPage';
import RegularTurn from './components/RegularTurn';
import SetupHub from './setup/SetupHub';
import SetupNewRun from './setup/SetupNewRun';
import SetupSessionsScreen from './setup/SetupSessionsScreen';
import SetupWorldBuilderScreen from './setup/SetupWorldBuilderScreen';
import AnalystPulse from './components/AnalystPulse';
import AdvancedPanel, { loadDirectStatPref, loadPlayMood, persistPlayMood } from './components/play/AdvancedPanel';
import CharacterCard from './components/hud/CharacterCard';
import { buildMemoryFacts } from './utils/memoryFacts';
import WorldGraph from './components/WorldGraph';

const API_BASE = 'http://127.0.0.1:8000';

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
    const [historyOpen, setHistoryOpen] = useState(true);
    const [hudOpen, setHudOpen] = useState(true);
    const [eventLog, setEventLog] = useState([]);
    const [lastDiagnostics, setLastDiagnostics] = useState(null);
    /** Top-level play screen: browser-style tab, not a modal */
    const [playTopTab, setPlayTopTab] = useState('chat');
    const [leftDrawerPanel, setLeftDrawerPanel] = useState(null); // characters | notes
    const [rightDrawerPanel, setRightDrawerPanel] = useState(null); // engine | context | graph
    const [worldWeb, setWorldWeb] = useState({ loading: false, error: '', nodes: [], edges: [] });
    const [directStatEdit, setDirectStatEdit] = useState(() => loadDirectStatPref());
    const [visualMood, setVisualMood] = useState(() => loadPlayMood());
    const [fontMode, setFontMode] = useState('neutral');
    const [viewMode, setViewMode] = useState('panels');
    const [rosterNonce, setRosterNonce] = useState(0);
    const [setupRoute, setSetupRoute] = useState('hub');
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
        document.body.setAttribute('data-play-mood', visualMood);
        persistPlayMood(visualMood);
    }, [visualMood]);

    useEffect(() => {
        setViewMode((v) => (v === 'systems' ? 'panels' : v));
    }, []);

    useEffect(() => {
        if (playTopTab !== 'settings') return;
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
    const [showCommandHelp, setShowCommandHelp] = useState(false);
    const [filteredCommands, setFilteredCommands] = useState([]);
    const [selectedCommandIndex, setSelectedCommandIndex] = useState(0);
    const [parameterSuggestions, setParameterSuggestions] = useState([]);
    const [selectedParamIndex, setSelectedParamIndex] = useState(0);
    const [showParamSuggestions, setShowParamSuggestions] = useState(false);


    // Audio State
    const [tracks, setTracks] = useState([]);
    const [currentTrack, setCurrentTrack] = useState('');
    const [isMuted, setIsMuted] = useState(false);
    const audioRef = useRef(null);

    const scrollRef = useRef(null);
    const flashTurnTimerRef = useRef(null);
    const [worldState, setWorldState] = useState('');
    const [flashTurnIdx, setFlashTurnIdx] = useState(null);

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

    const memoryFacts = useMemo(
        () => buildMemoryFacts({ worldState, eventLog, characters }),
        [worldState, eventLog, characters],
    );
    const playerCharacter = useMemo(
        () => characters.find((c) => (c.name || '').toLowerCase() === (userChar || '').toLowerCase()) || null,
        [characters, userChar],
    );
    const npcCharacters = useMemo(
        () => characters.filter((c) => (c.name || '').toLowerCase() !== (userChar || '').toLowerCase()),
        [characters, userChar],
    );

    const toggleLeftPanel = (panelId) => {
        setLeftDrawerPanel((prev) => (prev === panelId ? null : panelId));
    };

    const toggleRightPanel = (panelId) => {
        setRightDrawerPanel((prev) => (prev === panelId ? null : panelId));
    };

    const fetchWorldWeb = useCallback(async () => {
        try {
            setWorldWeb((w) => ({ ...w, loading: true, error: '' }));
            const res = await fetch(`${API_BASE}/api/world_web`);
            const data = await res.json();
            if (!res.ok) throw new Error(data?.detail || 'Failed to load world web');
            setWorldWeb({
                loading: false,
                error: '',
                nodes: Array.isArray(data.nodes) ? data.nodes : [],
                edges: Array.isArray(data.edges) ? data.edges : [],
            });
        } catch (err) {
            setWorldWeb({ loading: false, error: String(err), nodes: [], edges: [] });
        }
    }, []);

    useEffect(() => {
        if (playTopTab === 'graph') fetchWorldWeb();
    }, [playTopTab, fetchWorldWeb]);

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
        if (isSetup) {
            fetch(`${API_BASE}/api/tracks?world=${worldName}`)
                .then(res => res.json())
                .then(data => {
                    if (data.tracks && data.tracks.length > 0) {
                        setTracks(data.tracks);
                        setCurrentTrack(data.tracks[0]);
                    }
                })
                .catch(err => {
                    console.warn('Failed to fetch tracks. Falling back to DEMO.');
                    setIsDemoMode(true);
                    setTracks(['test_track.mp3']);
                    setCurrentTrack('test_track.mp3');
                });

            // Fetch Music Metadata
            fetch(`${API_BASE}/api/music_metadata?world=${worldName}`)
                .then(res => res.json())
                .then(data => setMusicMeta(data))
                .catch(err => console.warn('Failed to fetch music metadata'));
        }
    }, [isSetup, worldName]);

    useEffect(() => {
        if (audioRef.current && currentTrack) {
            audioRef.current.src = `http://127.0.0.1:8080/worlds/${worldName}/tracks/${currentTrack}`; 
            if (!isMuted) {
                audioRef.current.play().catch(e => console.warn('Audio auto-play blocked', e));
            }
        }
    }, [currentTrack, worldName]);

    useEffect(() => {
        if (audioRef.current) {
            audioRef.current.muted = isMuted;
        }
    }, [isMuted]);

    useEffect(() => {
        const fetchRoster = async () => {
            const applyRoster = (names, demo) => {
                if (demo) setIsDemoMode(true);
                else setIsDemoMode(false);
                setRoster(names);
                if (names.length > 0) {
                    setUserChar((u) => u || names[0].toLowerCase());
                }
            };
            try {
                const res = await fetch(`${API_BASE}/api/roster?world=${worldName}`, {
                    signal: AbortSignal.timeout(8000),
                });
                const data = await res.json().catch(() => ({}));
                const names = Array.isArray(data.roster) ? data.roster : [];
                if (res.ok && names.length > 0) {
                    applyRoster(names, false);
                    return;
                }
                console.warn('Roster empty or error:', res.status, data);
            } catch (err) {
                console.warn('Roster fetch failed:', err);
            }
            const demoRoster = ['Choso', 'Suguru Geto', 'Mahito'];
            applyRoster(demoRoster, true);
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

    const startEngine = async (e) => {
        e.preventDefault();
        setLoading(true);
        const finalScene = setupScene.trim();
        let entered = false;

        try {
            const res = await fetch(`${API_BASE}/api/init`, {
                method: 'POST', headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({
                    world: worldName,
                    mode: playMode || 'api',
                    characters: npcList,
                    user_character: userChar,
                    scene: finalScene,
                    session_label: sessionLabel || null,
                    token_economy_preset:
                        tokenEconomyPreset && tokenEconomyPreset !== 'off'
                            ? tokenEconomyPreset
                            : null,
                    rp_style: rpStyle,
                    use_inventory: useInventory,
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
                entered = true;
            } else {
                console.warn('Init failed:', res.status, await res.text().catch(() => ''));
            }
        } catch (err) {
            console.warn('Backend offline or init timed out:', err);
        } finally {
            setLoading(false);
            if (entered) {
                setScene(finalScene);
                setIsSetup(true);
                setSetupRoute('hub');
                setTurnLog([]);
                setEventLog([]);
                setSessionId(null);
                localStorage.removeItem('ELEPHANTTAVERN_SESSION_ID');
            }
        }
    };

    const submitTurn = async (e) => {
        e.preventDefault();
        if (!input.trim()) return;
        const cur = input;
        setInput('');
        setLoading(true);
        try {
            const res = await fetch(`${API_BASE}/api/turn`, {
                method: 'POST', headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ user_input: cur }),
                signal: AbortSignal.timeout(180000),
            });
            const data = await res.json();
            console.log('[ElephantTavern] turn response:', JSON.stringify(data, null, 2));
            if (data.error) { setTurns(prev => [...prev, { isError: true, text: data.error }]); }
            else {
                if (data.chrono) setChronoState(data.chrono);
                if (Array.isArray(data.global_inventory)) setGlobalInventory(data.global_inventory);
                // Check if this was a command execution
                const isCommand = cur.startsWith('/');
                const turnData = { ...data };
                
                // Only add user_input if it's not a command
                if (!isCommand) {
                    turnData.user_input = cur;
                }
                
                setTurns(prev => [...prev, turnData]);
                if (data.diagnostics) setLastDiagnostics(data.diagnostics);
                if (data.characters) setCharacters(data.characters);
                if (data.scene) setScene(data.scene);
                if (data.turn_count !== undefined) setTurnCount(data.turn_count);
                if (data.session_id) setSessionId(data.session_id);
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


                // Smart Music Logic
                if (smartBgm && data.music_mood) {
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
                        console.log(`[SmartBGM] Switching to ${bestTrack} based on mood: ${mood}`);
                        setCurrentTrack(bestTrack);
                    }
                }
            }
        } catch (err) {
            setTurns(prev => [...prev, {
                isError: true,
                text: "Neural Link Lost! Please check if your engine backend is running (npm start)."
            }]);
        } finally {
            setLoading(false);
        }
    };

    const portraitMap = {};
    characters.forEach(c => { if (c.portrait) portraitMap[c.name.toLowerCase()] = c.portrait; });

    // Fetch saved sessions on mount
    useEffect(() => {
        fetch(`${API_BASE}/api/sessions`)
            .then(res => res.json())
            .then(data => setSavedSessions(data.sessions || []))
            .catch(() => {});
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
                const reconstructed = (data.turn_log || []).map(entry => ({
                    ...entry,
                    user_input: entry.user_input,
                }));
                setTurns(reconstructed);
                setIsSetup(true);
            }
        } catch (err) {
            console.warn('Failed to load session:', err);
        } finally {
            setLoading(false);
        }
    };

    const deleteSession = async (sid) => {
        try {
            await fetch(`${API_BASE}/api/sessions/${sid}`, { method: 'DELETE' });
            setSavedSessions(prev => prev.filter(s => s.session_id !== sid));
            if (sid === sessionId) {
                localStorage.removeItem('ELEPHANTTAVERN_SESSION_ID');
            }
        } catch (err) {
            console.warn('Failed to delete session:', err);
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
        } catch (err) {
            console.warn('Export failed:', err);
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
            } catch (err) {
                console.warn('Import failed:', err);
            }
        };
        fileInput.click();
    };

    // ══ NEW SIMULATION (clear localStorage and return to setup) ══
    const newSimulation = async () => {
        try {
            await fetch(`${API_BASE}/api/reset`, { method: 'POST' });
        } catch {}
        localStorage.removeItem('ELEPHANTTAVERN_SESSION_ID');
        setIsSetup(false);
        setTurns([]);
        setCharacters([]);
        setScene('');
        setTurnLog([]);
        setEventLog([]);
        setSessionId(null);
        setTurnCount(0);
        setSetupRoute('hub');
        fetch(`${API_BASE}/api/sessions`)
            .then(res => res.json())
            .then(data => setSavedSessions(data.sessions || []))
            .catch(() => {});
    };

    // ══ SYNC PROGRESSION ══
    const syncProgression = async () => {
        try {
            const res = await fetch(`${API_BASE}/api/sync_progression`, { method: 'POST' });
            const data = await res.json();
            console.log('[Progression] Synced:', data);
            return data;
        } catch (err) {
            console.warn('Progression sync failed:', err);
        }
    };

    if (!isSetup) {
        if (setupRoute === 'new-run') {
            return (
                <SetupNewRun
                    onBack={() => setSetupRoute('hub')}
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
                />
            );
        }
        if (setupRoute === 'sessions') {
            return (
                <SetupSessionsScreen
                    onBack={() => setSetupRoute('hub')}
                    savedSessions={savedSessions}
                    loadSession={loadSession}
                    deleteSession={deleteSession}
                    exportSession={exportSession}
                    importSession={importSession}
                    loading={loading}
                />
            );
        }
        if (setupRoute === 'worlds') {
            return (
                <SetupWorldBuilderScreen
                    onBack={() => setSetupRoute('hub')}
                    apiBase={API_BASE}
                    worldName={worldName}
                    setWorldName={setWorldName}
                    onRosterRefresh={handleAuthoringSaved}
                />
            );
        }
        return (
            <SetupHub
                onNewRun={() => setSetupRoute('new-run')}
                onSessions={() => setSetupRoute('sessions')}
                onWorldBuilder={() => setSetupRoute('worlds')}
                isDemoMode={isDemoMode}
            />
        );
    }

    return (
        <div className="app-shell app-shell--play">
            <audio ref={audioRef} loop />
            <div className="global-topbar">
                <button type="button" className={`gtab ${playTopTab === 'chat' ? 'active' : ''}`} onClick={() => setPlayTopTab('chat')}>Chat</button>
                <button type="button" className={`gtab ${playTopTab === 'graph' ? 'active' : ''}`} onClick={() => setPlayTopTab('graph')}>Graph</button>
                <button type="button" className={`gtab ${playTopTab === 'settings' ? 'active' : ''}`} onClick={() => setPlayTopTab('settings')}>Settings</button>
            </div>

            {playTopTab === 'chat' && (
                <div
                    className="workspace-shell"
                    style={{
                        gridTemplateColumns: `50px ${leftDrawerPanel ? '320px' : '0px'} 1fr ${rightDrawerPanel ? '320px' : '0px'} 50px`,
                    }}
                >
                    <div className="workspace-rail left">
                        <button type="button" className={`rail-btn ${leftDrawerPanel === 'characters' ? 'active' : ''}`} onClick={() => toggleLeftPanel('characters')} title="Characters">Char</button>
                        <button type="button" className={`rail-btn ${leftDrawerPanel === 'music' ? 'active' : ''}`} onClick={() => toggleLeftPanel('music')} title="Music">Music</button>
                        <button type="button" className={`rail-btn ${leftDrawerPanel === 'lore' ? 'active' : ''}`} onClick={() => toggleLeftPanel('lore')} title="Lore">Lore</button>
                        <button type="button" className={`rail-btn ${leftDrawerPanel === 'style' ? 'active' : ''}`} onClick={() => toggleLeftPanel('style')} title="Style">Style</button>
                        <button type="button" className="rail-btn rail-btn--bottom" onClick={() => newSimulation()} title="New chat">New</button>
                    </div>

                    <aside className={`workspace-drawer left ${leftDrawerPanel ? 'open' : ''}`}>
                        {leftDrawerPanel === 'characters' && (
                            <div className="wing-panel">
                                <h3 className="wing-title">Active NPCs</h3>
                                {npcCharacters.map((c, i) => (
                                    <CharacterCard
                                        key={`${c.name}-${i}`}
                                        character={c}
                                        resourceConfig={(worldConfig?.ui_config?.resources || []).length ? worldConfig.ui_config.resources : [{ key: 'hp', display: 'HP', color: '#ef4444', max_key: 'max_hp' }, { key: 'energy', display: 'Energy', color: '#6366f1', max_key: 'max_energy' }]}
                                        showCooldowns
                                        showStatusEffects
                                        index={i}
                                        onPatch={directStatEdit ? patchCharacter : undefined}
                                        godMode={!!directStatEdit}
                                        userCharacterName={userChar}
                                    />
                                ))}
                            </div>
                        )}
                        {leftDrawerPanel === 'music' && (
                            <div className="wing-panel">
                                <h3 className="wing-title">Music Management</h3>
                                <label className="wing-row"><input type="checkbox" checked={!isMuted} onChange={(e) => setIsMuted(!e.target.checked)} /> Audio enabled</label>
                                {tracks.length > 0 ? (
                                    <select className="adv-select" value={currentTrack} onChange={(e) => setCurrentTrack(e.target.value)}>
                                        {tracks.map((t) => (
                                            <option key={t} value={t}>{t}</option>
                                        ))}
                                    </select>
                                ) : (
                                    <div className="wing-row">No tracks in this world.</div>
                                )}
                                <label className="wing-row"><input type="checkbox" checked={smartBgm} onChange={(e) => setSmartBgm(e.target.checked)} /> Smart BGM</label>
                            </div>
                        )}
                        {leftDrawerPanel === 'lore' && (
                            <div className="wing-panel">
                                <h3 className="wing-title">Lore</h3>
                                <div className="wing-scroll">
                                    {memoryFacts.slice(0, 80).map((f) => (
                                        <div key={f.id} className="note-row">
                                            <div className="note-k">[{f.tag}]</div>
                                            <div className="note-v">{f.label}</div>
                                        </div>
                                    ))}
                                </div>
                                <button type="button" className="adv-btn" onClick={() => setPlayTopTab('graph')}>
                                    Open World Graph
                                </button>
                            </div>
                        )}
                        {leftDrawerPanel === 'style' && (
                            <div className="wing-panel">
                                <h3 className="wing-title">Style Customization</h3>
                                <label className="wing-row">Color scheme</label>
                                <div className="adv-actions">
                                    {['dusk', 'paper', 'noir'].map((m) => (
                                        <button key={m} type="button" className="adv-btn" onClick={() => setVisualMood(m)}>{m}</button>
                                    ))}
                                </div>
                                <label className="wing-row">Mode</label>
                                <div className="adv-actions">
                                    <button type="button" className="adv-btn" onClick={() => setViewMode('panels')}>Manga</button>
                                    <button type="button" className="adv-btn" onClick={() => setViewMode('regular')}>Text</button>
                                </div>
                            </div>
                        )}
                        {!leftDrawerPanel && (
                            <div className="wing-panel">
                                <h3 className="wing-title">Story Content</h3>
                                <div className="wing-row">Choose a section from the left rail.</div>
                            </div>
                        )}
                    </aside>

                    <main className="workspace-stage">
                        <div className="stage-scroll" ref={scrollRef}>
                            <div className="stage-inner">
                                {turns.length === 0 && (
                                    <div className="play-empty-wrap">
                                        <p className="empty empty--play">Say something to begin.</p>
                                    </div>
                                )}
                                {viewMode === 'panels'
                                    ? turns.map((t, i) => (
                                          <div key={i} id={`et-turn-${i}`} className={`et-turn-wrap ${flashTurnIdx === i ? 'et-turn-wrap--flash' : ''}`}>
                                              <MangaPage turn={t} idx={i} scene={scene} portraitMap={portraitMap} userChar={userChar} startChapter={startChapter} characters={characters} />
                                          </div>
                                      ))
                                    : turns.map((t, i) => (
                                          <div key={i} id={`et-turn-${i}`} className={`et-turn-wrap ${flashTurnIdx === i ? 'et-turn-wrap--flash' : ''}`}>
                                              <RegularTurn turn={t} idx={i} userChar={userChar} isLatest={i === turns.length - 1} loading={loading} portraitMap={portraitMap} characters={characters} />
                                          </div>
                                      ))}
                            </div>
                        </div>
                        <div className="input-zone">
                            <AnalystPulse active={loading} />
                            {input.startsWith('/') && filteredCommands.length > 0 && (
                                <div className="command-autocomplete">
                                    {filteredCommands.map((cmd, i) => (
                                        <div key={cmd.command} className={`command-autocomplete-item ${i === selectedCommandIndex ? 'selected' : ''}`} onClick={() => selectCommand(cmd.command)}>
                                            <code>{cmd.command}</code>
                                            <span>{cmd.description}</span>
                                        </div>
                                    ))}
                                </div>
                            )}
                            {input.startsWith('/') && showParamSuggestions && parameterSuggestions.length > 0 && (
                                <div className="parameter-autocomplete">
                                    {parameterSuggestions.map((param, i) => (
                                        <div key={param} className={`parameter-autocomplete-item ${i === selectedParamIndex ? 'selected' : ''}`} onClick={() => selectParameter(param)}>
                                            <code>{param}</code>
                                        </div>
                                    ))}
                                </div>
                            )}
                            <form className="input-form" onSubmit={submitTurn}>
                                <textarea
                                    value={input}
                                    onChange={handleInputChange}
                                    onKeyDown={handleInputKeyDown}
                                    placeholder={input.startsWith('/') ? 'Enter slash command...' : 'Declare your action… (Shift+Enter new line)'}
                                    disabled={loading}
                                    autoFocus
                                    autoComplete="off"
                                    rows={2}
                                    className={`input-field ${input.startsWith('/') ? 'command-input' : ''}`}
                                />
                                <button className="input-btn" type="submit" disabled={loading}>{loading ? '···' : 'Send'}</button>
                            </form>
                        </div>
                    </main>

                    <aside className={`workspace-drawer right ${rightDrawerPanel ? 'open' : ''}`}>
                        {rightDrawerPanel === 'player' && (
                            <div className="wing-panel">
                                <h3 className="wing-title">Player</h3>
                                {playerCharacter && (
                                    <CharacterCard
                                        key={`${playerCharacter.name}-player`}
                                        character={playerCharacter}
                                        resourceConfig={(worldConfig?.ui_config?.resources || []).length ? worldConfig.ui_config.resources : [{ key: 'hp', display: 'HP', color: '#ef4444', max_key: 'max_hp' }, { key: 'energy', display: 'Energy', color: '#6366f1', max_key: 'max_energy' }]}
                                        showCooldowns
                                        showStatusEffects
                                        index={0}
                                        onPatch={directStatEdit ? patchCharacter : undefined}
                                        godMode={!!directStatEdit}
                                        userCharacterName={userChar}
                                    />
                                )}
                                <div className="wing-row mono">Turns: {turnCount}</div>
                                <div className="wing-row mono">Day: {chronoState?.day ?? 1} · {String(Math.floor((chronoState?.minutes || 0) / 60)).padStart(2, '0')}:{String((chronoState?.minutes || 0) % 60).padStart(2, '0')}</div>
                                <div className="wing-row mono">Inventory items: {(playerCharacter?.state?.inventory || []).length} | Global: {globalInventory.length}</div>
                                <label className="wing-row">
                                    <input type="checkbox" checked={directStatEdit} onChange={(e) => setDirectStatEdit(e.target.checked)} />
                                    Enable direct stat editing
                                </label>
                            </div>
                        )}
                        {rightDrawerPanel === 'quick' && (
                            <div className="wing-panel">
                                <h3 className="wing-title">Quick Settings</h3>
                                <label className="wing-row"><input type="checkbox" checked={smartBgm} onChange={(e) => setSmartBgm(e.target.checked)} /> Smart BGM</label>
                                <label className="wing-row">Font
                                    <select className="adv-select" value={fontMode} onChange={(e) => setFontMode(e.target.value)}>
                                        <option value="neutral">Neutral</option>
                                        <option value="jjk">Themed</option>
                                    </select>
                                </label>
                                <label className="wing-row">Token budget
                                    <select className="adv-select" value={tokenEconomyPreset} onChange={(e) => setTokenEconomyPreset(e.target.value)}>
                                        <option value="off">Off</option>
                                        <option value="moderate">Moderate</option>
                                        <option value="aggressive">Aggressive</option>
                                    </select>
                                </label>
                            </div>
                        )}
                        {rightDrawerPanel === 'diagnostics' && (
                            <div className="wing-panel">
                                <h3 className="wing-title">Diagnostics</h3>
                                <div className="wing-row mono">Validation: {lastDiagnostics?.validation_verdict || '—'}</div>
                                <div className="wing-row mono">Tier: {lastDiagnostics?.tier || '—'}</div>
                                <div className="wing-row mono">RAG path: {lastDiagnostics?.retrieval?.path || '—'}</div>
                                <div className="wing-row mono">Session tokens: {Number(lastDiagnostics?.token_totals_session?.prompt || 0) + Number(lastDiagnostics?.token_totals_session?.completion || 0)}</div>
                            </div>
                        )}
                        {rightDrawerPanel === 'context' && (
                            <div className="wing-panel">
                                <h3 className="wing-title">Context</h3>
                                <div className="wing-scroll">
                                    {memoryFacts.slice(0, 80).map((f) => (
                                        <div key={f.id} className="note-row">
                                            <div className="note-k">[{f.tag}]</div>
                                            <div className="note-v">{f.label}</div>
                                        </div>
                                    ))}
                                </div>
                            </div>
                        )}
                    </aside>

                    <div className="workspace-rail right">
                        <button type="button" className={`rail-btn ${rightDrawerPanel === 'player' ? 'active' : ''}`} onClick={() => toggleRightPanel('player')} title="Player">Ply</button>
                        <button type="button" className={`rail-btn ${rightDrawerPanel === 'quick' ? 'active' : ''}`} onClick={() => toggleRightPanel('quick')} title="Quick settings">Qck</button>
                        <button type="button" className={`rail-btn ${rightDrawerPanel === 'diagnostics' ? 'active' : ''}`} onClick={() => toggleRightPanel('diagnostics')} title="Diagnostics">Diag</button>
                        <button type="button" className={`rail-btn ${rightDrawerPanel === 'context' ? 'active' : ''}`} onClick={() => toggleRightPanel('context')} title="Context">Ctx</button>
                    </div>
                </div>
            )}

            {playTopTab === 'graph' && (
                <div className="lore-stage">
                    <div className="lore-inner">
                        <h2>World Graph</h2>
                        <div className="adv-actions">
                            <button type="button" className="adv-btn" onClick={fetchWorldWeb}>Refresh graph</button>
                        </div>
                        {worldWeb.error && <p className="wing-row mono">{worldWeb.error}</p>}
                        <p className="wing-row mono">Nodes: {worldWeb.nodes.length} · Edges: {worldWeb.edges.length}</p>
                        <WorldGraph nodes={worldWeb.nodes} edges={worldWeb.edges} />
                    </div>
                </div>
            )}

            {playTopTab === 'settings' && (
                <AdvancedPanel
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
            )}
        </div>
    );
}
