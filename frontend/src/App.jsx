import { useState, useEffect, useRef } from 'react';
import HUD from './components/HUD';
import MangaPage from './components/MangaPage';
import HistoryPanel from './components/hud/HistoryPanel';
import RegularTurn from './components/RegularTurn';
import SystemsView from './components/SystemsView';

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
    const [debugOpen, setDebugOpen] = useState(false);
    const [lastDiagnostics, setLastDiagnostics] = useState(null);
    const [fontMode, setFontMode] = useState('jjk');
    const [viewMode, setViewMode] = useState('panels');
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

    // Available slash commands
    const slashCommands = [
        { command: '/spawn', description: 'Spawn a character', syntax: '/spawn "CharacterName"' },
        { command: '/damage', description: 'Deal damage to character', syntax: '/damage amount character' },
        { command: '/heal', description: 'Heal a character', syntax: '/heal amount character' },
        { command: '/condition', description: 'Apply status effect', syntax: '/condition "effect" duration character' },
        { command: '/remove', description: 'Remove character from scene', syntax: '/remove character' },
        { command: '/dead', description: 'Remove character from scene', syntax: '/dead character' },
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
                else if (command === '/damage' || command === '/heal' || command === '/remove' || command === '/dead') {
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
    }, [worldName]);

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
        const finalScene = e.target.scene.value.trim();
        let entered = false;

        try {
            const res = await fetch(`${API_BASE}/api/init`, {
                method: 'POST', headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({
                    world: worldName,
                    mode: e.target.mode.value || 'api',
                    characters: npcList,
                    user_character: userChar,
                    scene: finalScene,
                    session_label: sessionLabel || null,
                }),
                signal: AbortSignal.timeout(120000),
            });
            if (res.ok) {
                const d = await res.json();
                if (d.characters) setCharacters(d.characters);
                if (d.config) setWorldConfig(d.config);
                if (d.turn_count !== undefined) setTurnCount(d.turn_count);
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
        // Refresh saved sessions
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

    if (!isSetup) return (
        <div className="setup-wrap">
            <div className="setup-card apo">
                <h1>ElephantTavern</h1>
                <p className="setup-sub">Memory-forward narrative engine · words, panels, and deterministic state</p>
                {isDemoMode && <div style={{background: '#622', color: '#fff', textAlign: 'center', padding: '0.4rem', fontSize: '0.7rem', letterSpacing: '.1em', marginBottom: '1rem'}}>⚠️ API OFFLINE — DEMO MODE ACTIVE</div>}
                <div className="setup-layout">
                    <div className="setup-main">
                        <form onSubmit={startEngine}>
                            <div className="sf-grid">
                                <div className="sf">
                                    <label>API</label>
                                    <select name="mode">
                                        <option value="api">Groq Cloud (Default)</option>
                                        <option value="local">Ollama Local</option>
                                    </select>
                                </div>

                                <div className="sf">
                                    <label>World</label>
                                    <input
                                        name="world"
                                        value={worldName}
                                        onChange={(e) => setWorldName(e.target.value.toLowerCase())}
                                        autoComplete="off"
                                    />
                                </div>

                                <div className="sf">
                                    <label>Character</label>
                                    <select name="user" value={userChar} onChange={handleUserChange}>
                                        {roster.map(c => <option key={c} value={c.toLowerCase()}>{c}</option>)}
                                    </select>
                                </div>

                                <div className="sf">
                                    <label>Scene Title</label>
                                    <input name="scene" defaultValue="Shibuya Ruins" autoComplete="off" />
                                </div>

                                <div className="sf">
                                    <label>Start Chapter</label>
                                    <input 
                                        value={startChapter}
                                        onChange={(e) => setStartChapter(e.target.value)}
                                        placeholder="Chapter Name (Optional)"
                                        autoComplete="off"
                                    />
                                </div>

                                <div className="sf">
                                    <label>Font Mode</label>
                                    <select value={fontMode} onChange={(e) => setFontMode(e.target.value)}>
                                        <option value="jjk">JJK Style (CCWild)</option>
                                        <option value="neutral">Neutral UI Font</option>
                                    </select>
                                </div>

                                <div className="sf" style={{ gridColumn: '1 / -1' }}>
                                    <label>Session Name</label>
                                    <input 
                                        value={sessionLabel}
                                        onChange={(e) => setSessionLabel(e.target.value)}
                                        placeholder="Auto-generated if empty"
                                        autoComplete="off"
                                    />
                                </div>
                            </div>

                            <div className="sf" style={{ marginTop: '1.5rem' }}>
                                <label>Participants</label>
                                <div className="char-grid">
                                    {roster.map(c => {
                                        const low = c.toLowerCase();
                                        if (low === userChar) return null;
                                        const isActive = npcList.includes(low);
                                        return (
                                            <button
                                                key={c}
                                                type="button"
                                                className={`char-tag ${isActive ? 'active' : ''}`}
                                                onClick={() => toggleNpc(c)}
                                            >
                                                {c}
                                            </button>
                                        )
                                    })}
                                </div>
                            </div>

                            <button className="setup-btn" type="submit" disabled={loading}>{loading ? 'STARTING...' : 'START SIMULATION'}</button>
                        </form>
                    </div>

                    <div className="setup-side">
                        <div className="session-section" style={{ marginTop: 0, paddingTop: 0, borderTop: 'none' }}>
                            <div className="session-section-label">Sessions</div>
                            {savedSessions.length > 0 ? (
                                <>
                                    <div className="session-list">
                                        {savedSessions.map(s => (
                                            <div key={s.session_id} className="session-card">
                                                <div className="sc-top">
                                                    <span className="sc-label">{s.label || s.session_id}</span>
                                                    <div style={{display:'flex', gap:'4px'}}>
                                                        <button className="sc-export btn-knt" onClick={() => exportSession(s.session_id)} title="Export">↓</button>
                                                        <button className="sc-delete btn-knt" onClick={() => deleteSession(s.session_id)}>✕</button>
                                                    </div>
                                                </div>
                                                <div className="sc-meta">
                                                    <span>{s.world}</span>
                                                    <span>Turn {s.turn_count}</span>
                                                    <span>{s.user_character}</span>
                                                </div>
                                                <div className="sc-meta">
                                                    <span>{s.updated_at ? new Date(s.updated_at).toLocaleDateString() : ''}</span>
                                                </div>
                                                <button className="sc-load btn-knt" onClick={() => loadSession(s.session_id)}>LOAD</button>
                                            </div>
                                        ))}
                                    </div>
                                    <button 
                                        className="setup-btn" 
                                        type="button"
                                        onClick={importSession} 
                                        style={{ marginTop: '1rem', background: '#222', fontSize: '1rem' }}
                                    >
                                        IMPORT SESSION
                                    </button>
                                </>
                            ) : (
                                <button 
                                    className="setup-btn" 
                                    type="button"
                                    onClick={importSession} 
                                    style={{ marginTop: '0.5rem', background: '#222', fontSize: '1rem' }}
                                >
                                    IMPORT SESSION
                                </button>
                            )}
                        </div>
                    </div>
                </div>
            </div>
        </div>
    );

    return (
        <div style={{ display: 'flex', width: '100%', height: '100vh', background: 'var(--BG)', position: 'relative', overflow: 'hidden' }}>
            <audio ref={audioRef} loop />
            <HUD
                isOpen={hudOpen}
                characters={characters}
                scene={scene}
                isMuted={isMuted}
                setIsMuted={setIsMuted}
                tracks={tracks}
                currentTrack={currentTrack}
                setCurrentTrack={setCurrentTrack}
                isDemoMode={isDemoMode}
                smartBgm={smartBgm}
                setSmartBgm={setSmartBgm}
                fontMode={fontMode}
                setFontMode={setFontMode}
                viewMode={viewMode}
                setViewMode={setViewMode}
                apiStatus={apiStatus}
                worldConfig={worldConfig}
                turnCount={turnCount}
                onHistoryToggle={() => setHistoryOpen(!historyOpen)}
                sessionId={sessionId}
            />

            <div className="pullbar" onClick={() => setHudOpen(!hudOpen)} title={hudOpen ? "Collapse HUD" : "Expand HUD"}>
                <div className="pullbar-pattern" />
                <span className="pb-icon">{hudOpen ? '‹' : '›'}</span>
            </div>

            <div style={{ flex: 1, display: 'flex', flexDirection: 'column', position: 'relative', minWidth: 0 }}>
                <div ref={scrollRef} className="scroll-host" style={{ flex: 1, overflowY: 'auto', padding: '1rem 1.5rem', paddingBottom: 110 }}>
                    {turns.length === 0 && (
                        <div style={{ minHeight: '62vh', display: 'flex', alignItems: 'center', justifyContent: 'center' }}>
                            <p className="empty">AWAITING ACTION</p>
                        </div>
                    )}
                    {viewMode === 'panels' ? (
                        turns.map((t, i) => <MangaPage key={i} turn={t} idx={i} scene={scene} portraitMap={portraitMap} userChar={userChar} startChapter={startChapter} />)
                    ) : viewMode === 'regular' ? (
                        turns.map((t, i) => (
                            <RegularTurn
                                key={i}
                                turn={t}
                                idx={i}
                                userChar={userChar}
                                isLatest={i === turns.length - 1}
                                loading={loading}
                                portraitMap={portraitMap}
                            />
                        ))
                    ) : (
                        <SystemsView
                            turns={turns}
                            eventLog={eventLog}
                            loading={loading}
                            scene={scene}
                        />
                    )}

                    {loading && <p className="loading-p">RECALLING THE SCENE</p>}
                </div>
                <div className="input-zone">
                    {(input.startsWith('/') && filteredCommands.length > 0) && (
                        <div className="command-autocomplete">
                            {filteredCommands.map((cmd, i) => (
                                <div 
                                    key={cmd.command}
                                    className={`command-autocomplete-item ${i === selectedCommandIndex ? 'selected' : ''}`}
                                    onClick={() => selectCommand(cmd.command)}
                                >
                                    <code>{cmd.command}</code>
                                    <span>{cmd.description}</span>
                                </div>
                            ))}
                        </div>
                    )}
                    {(input.startsWith('/') && showParamSuggestions && parameterSuggestions.length > 0) && (
                        <div className="parameter-autocomplete">
                            {parameterSuggestions.map((param, i) => (
                                <div 
                                    key={param}
                                    className={`parameter-autocomplete-item ${i === selectedParamIndex ? 'selected' : ''}`}
                                    onClick={() => selectParameter(param)}
                                >
                                    <code>{param}</code>
                                    {input.trim().split(' ')[0] === '/spawn' && <span className="param-type">Character</span>}
                                    {(input.trim().split(' ')[0] === '/damage' || input.trim().split(' ')[0] === '/heal' || input.trim().split(' ')[0] === '/remove' || input.trim().split(' ')[0] === '/dead') && <span className="param-type">Target</span>}
                                    {input.trim().split(' ')[0] === '/condition' && <span className="param-type">Status Effect</span>}
                                </div>
                            ))}
                        </div>
                    )}
                    <form className="input-form" onSubmit={submitTurn}>
                        <textarea
                            value={input}
                            onChange={handleInputChange}
                            onKeyDown={handleInputKeyDown}
                            placeholder={input.startsWith('/') ? "Enter slash command..." : "Declare your action… (Shift+Enter new line)"}
                            disabled={loading}
                            autoFocus
                            autoComplete="off"
                            rows={2}
                            className={`input-field ${input.startsWith('/') ? 'command-input' : ''}`}
                            title="Enter sends. Shift+Enter adds a new line."
                        />
                        <button className="input-btn" type="submit" disabled={loading}>{loading ? '···' : 'STRIKE'}</button>
                    </form>
                </div>
            </div>

            <div
                className="pullbar"
                onClick={() => setHistoryOpen(!historyOpen)}
                title={historyOpen ? "Collapse Session Log" : "Expand Session Log"}
                style={{ position: 'fixed', right: historyOpen ? 380 : 0, top: 0, height: '100vh', zIndex: 140 }}
            >
                <div className="pullbar-pattern" />
                <span className="pb-icon">{historyOpen ? '›' : '‹'}</span>
            </div>

            <HistoryPanel 
                isOpen={historyOpen} 
                onClose={() => setHistoryOpen(false)} 
                turnLog={turnLog} 
                eventLog={eventLog}
                onExport={() => exportSession()}
                onNewSimulation={newSimulation}
                onSyncProgression={syncProgression}
                debugOpen={debugOpen}
                setDebugOpen={setDebugOpen}
                diagnostics={lastDiagnostics}
            />
        </div>
    );
}
