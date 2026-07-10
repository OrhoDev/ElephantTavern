import { useState, useCallback, useRef, useEffect } from 'react';
import { userInputFromTurnLog } from '../utils/turnEditing';
import { scoreMusicMood } from '../utils/playPreferences';
import { expandDialoguePlaceholders } from '../utils/dialoguePlaceholders';
import { extractStreamingNarration } from '../utils/streamNarration';
import { getStreamNarrationEnabled } from '../utils/playStreaming';
import { buildPlayTurnStatusLines } from '../components/play/PlayTurnStatus';

import { API_BASE } from '../utils/apiBase';

function initFetchSignal(ms, parentSignal) {
    const ac = new AbortController();
    const timer = setTimeout(() => ac.abort(new DOMException('Init timed out', 'TimeoutError')), ms);
    const onParentAbort = () => ac.abort(parentSignal.reason);
    if (parentSignal) {
        if (parentSignal.aborted) onParentAbort();
        else parentSignal.addEventListener('abort', onParentAbort, { once: true });
    }
    return {
        signal: ac.signal,
        cancel: () => {
            clearTimeout(timer);
            if (parentSignal) parentSignal.removeEventListener('abort', onParentAbort);
        },
    };
}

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
    'blocked',
    'reason',
    'rule',
    'message',
];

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

export function useChatState({ musicCallbacks, onNotify } = {}) {
    const [turns, setTurns] = useState([]);
    const [characters, setCharacters] = useState([]);
    const [scene, setScene] = useState('');
    const [input, setInput] = useState('');
    const [loading, setLoading] = useState(false);
    const [turnCount, setTurnCount] = useState(0);
    const [worldState, setWorldState] = useState('');
    const [turnLog, setTurnLog] = useState([]);
    const [eventLog, setEventLog] = useState([]);
    const [lastDiagnostics, setLastDiagnostics] = useState(null);
    const [playTurnStatusLines, setPlayTurnStatusLines] = useState([]);
    const [chronoState, setChronoState] = useState(null);
    const [sessionPrefs, setSessionPrefs] = useState({ chapter_turns: 20, chapter_names: {} });
    const [globalInventory, setGlobalInventory] = useState([]);

    const [sessionId, setSessionId] = useState(null);
    const [chatMode, setChatMode] = useState('');
    const [targetCharacterId, setTargetCharacterId] = useState('');
    const [savedSessions, setSavedSessions] = useState([]);
    const [sessionsLoaded, setSessionsLoaded] = useState(false);

    const [draftBusyTurnIdx, setDraftBusyTurnIdx] = useState(null);
    const latestUserPromptOverrideRef = useRef(null);
    const initAbortRef = useRef(null);
    const analystPollRef = useRef(null);

    const clearAnalystPoll = useCallback(() => {
        if (analystPollRef.current) {
            clearTimeout(analystPollRef.current);
            analystPollRef.current = null;
        }
    }, []);

    const pollSessionLiveAfterAnalyst = useCallback((diagnostics) => {
        const ap = diagnostics?.analyst_pipeline;
        const deferred = Boolean(ap?.deferred || ap?.reason === 'queued_background');
        if (!deferred) return;

        clearAnalystPoll();
        let attempts = 0;
        const maxAttempts = 15;

        const poll = async () => {
            attempts += 1;
            try {
                const res = await fetch(`${API_BASE}/api/session/live`, {
                    signal: AbortSignal.timeout(8000),
                });
                if (!res.ok) return;
                const data = await res.json();
                if (Array.isArray(data.characters) && data.characters.length) {
                    setCharacters(data.characters);
                }
                if (typeof data.scene === 'string' && data.scene.trim()) {
                    setScene(data.scene);
                }
                if (Array.isArray(data.global_inventory)) setGlobalInventory(data.global_inventory);
                if (data.chrono) setChronoState(data.chrono);

                const pending = Boolean(data.pending_analyst);
                const merged = Boolean(data.analyst?.deferred_state_merged);
                const summary = Array.isArray(data.analyst?.summary_lines)
                    ? data.analyst.summary_lines.filter(Boolean)
                    : [];

                if (!pending && (merged || summary.length)) {
                    if (summary.length) {
                        onNotify?.(summary.join(' · '), 'info', 6000);
                    }
                    setPlayTurnStatusLines((prev) => {
                        const base = prev.filter((l) => l !== 'World state updated');
                        return [...base, 'World state updated'];
                    });
                    const td = data.turn_diagnostics;
                    if (td?.analyst_pipeline) {
                        setLastDiagnostics((prev) => ({
                            ...(prev && typeof prev === 'object' ? prev : {}),
                            analyst_pipeline: td.analyst_pipeline,
                            agenda_tick: td.agenda_tick ?? prev?.agenda_tick,
                        }));
                    }
                }

                if (pending && attempts < maxAttempts) {
                    analystPollRef.current = setTimeout(poll, 2000);
                }
            } catch {
                if (attempts < maxAttempts) {
                    analystPollRef.current = setTimeout(poll, 2000);
                }
            }
        };

        analystPollRef.current = setTimeout(poll, 2000);
    }, [clearAnalystPoll, onNotify, setLastDiagnostics]);

    useEffect(() => () => clearAnalystPoll(), [clearAnalystPoll]);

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
            const merged = { ...out[targetIdx], ...normalized };
            delete merged._pending;
            out[targetIdx] = merged;
            return out;
        });
        setTurnLog((prev) => {
            if (!Number.isFinite(targetTurnNo)) return prev;
            return prev.map((entry) =>
                Number(entry?.turn) === targetTurnNo
                    ? { ...entry, ...normalized }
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
        if (normalized.session_prefs) setSessionPrefs(normalized.session_prefs);
        if (Array.isArray(normalized.global_inventory)) setGlobalInventory(normalized.global_inventory);
    }, []);

    const submitTurn = useCallback(async (e, {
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
    } = {}) => {
        if (e?.preventDefault) e.preventDefault();
        if (loading) return;
        if (!input.trim()) return;
        const cur = input;
        const hadSessionId = Boolean(sessionId);
        setInput('');
        setLoading(true);
        let streamTurnIndex = null;
        setTurns((prev) => {
            streamTurnIndex = prev.length;
            return [
                ...prev,
                {
                    user_input: cur,
                    turn: Number.isFinite(turnCount) ? turnCount + 1 : prev.length + 1,
                    _pending: true,
                },
            ];
        });
        const replaceOrAppendTurn = (turn) => {
            setTurns((prev) => {
                if (streamTurnIndex !== null && streamTurnIndex < prev.length) {
                    const out = [...prev];
                    out[streamTurnIndex] = turn;
                    return out;
                }
                return [...prev, turn];
            });
        };

        const applySmartMusic = (data) => {
            if (!smartBgm || !data?.music_mood || !musicMeta || !setCurrentTrack) return;
            const mood = data.music_mood.toLowerCase();
            let bestTrack = null;
            let bestScore = -1;
            Object.entries(musicMeta).forEach(([track, tags]) => {
                const score = scoreMusicMood(mood, tags);
                if (score > bestScore) {
                    bestScore = score;
                    bestTrack = track;
                }
            });
            if (bestTrack && bestScore > 0 && bestTrack !== currentTrack) {
                if (!musicPlaybackActive && smartBgmAutoplay && setMusicPlaybackActive) {
                    setMusicPlaybackActive(true);
                }
                if (musicPlaybackActive || smartBgmAutoplay) {
                    setCurrentTrack(bestTrack);
                }
            }
        };

        const applyCompletedTurn = (data) => {
            if (data.error) {
                replaceOrAppendTurn({ isError: true, text: data.error, user_input: cur });
                if (data.diagnostics) setLastDiagnostics(data.diagnostics);
                return;
            }
            if (data.blocked) {
                const normalizedTurn = normalizeTurn({
                    ...data,
                    user_input: cur,
                    turn: Number.isFinite(Number(data.turn_count)) ? Number(data.turn_count) : turnCount,
                });
                if (data.diagnostics) setLastDiagnostics(data.diagnostics);
                if (data.characters) setCharacters(data.characters);
                replaceOrAppendTurn(normalizedTurn);
                setTurnLog((prev) => [
                    ...prev,
                    {
                        turn: data.turn_count ?? prev.length + 1,
                        user_input: cur,
                        panels: data.panels || [],
                        scene: data.scene || scene,
                        timestamp: new Date().toISOString(),
                        blocked: true,
                    },
                ]);
                return;
            }

            const normalizedTurn = normalizeTurn(data);
            if (data.chrono) setChronoState(data.chrono);
            if (data.session_prefs) setSessionPrefs(data.session_prefs);
            if (Array.isArray(data.global_inventory)) setGlobalInventory(data.global_inventory);
            const isCommand = cur.startsWith('/');
            if (!normalizedTurn.user_input && !isCommand) normalizedTurn.user_input = cur;
            delete normalizedTurn._pending;
            delete normalizedTurn._isStreaming;
            replaceOrAppendTurn(normalizedTurn);
            if (data.diagnostics) {
                setLastDiagnostics(data.diagnostics);
                setPlayTurnStatusLines(buildPlayTurnStatusLines(data.diagnostics));
                pollSessionLiveAfterAnalyst(data.diagnostics);
            }
            if (data.characters) setCharacters(data.characters);
            if (data.scene) setScene(data.scene);
            if (data.turn_count !== undefined) setTurnCount(data.turn_count);
            if (data.session_id) {
                setSessionId(data.session_id);
                if (!hadSessionId) {
                    fetch(`${API_BASE}/api/sessions`)
                        .then((r) => r.json())
                        .then((d) => setSavedSessions(d.sessions || []))
                        .catch(() => {});
                }
            }
            if (data.event_log) setEventLog(data.event_log);
            if (typeof data.world_state === 'string') setWorldState(data.world_state);

            setTurnLog((prev) => [
                ...prev,
                {
                    turn: data.turn_count || prev.length,
                    user_input: isCommand ? null : cur,
                    panels: data.panels || [],
                    scene: data.scene || scene,
                    timestamp: new Date().toISOString(),
                },
            ]);

            if (isCommand) {
                setShowCommandHelp?.(false);
                setFilteredCommands?.([]);
                setShowParamSuggestions?.(false);
                setParameterSuggestions?.([]);
            }
            applySmartMusic(data);
        };

        const runTurnRequest = async (useStream) => {
            const res = await fetch(`${API_BASE}/api/turn`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ user_input: cur, stream: !!useStream }),
                signal: AbortSignal.timeout(180000),
            });
            if (!res.ok) {
                const errBody = await res.json().catch(() => ({}));
                throw new Error(errBody.detail || errBody.error || `HTTP ${res.status}`);
            }
            if (!useStream || !res.body?.getReader) {
                applyCompletedTurn(await res.json());
                return;
            }
            const reader = res.body.getReader();
            const decoder = new TextDecoder();
            let buffer = '';
            let rawStreamText = '';
            while (true) {
                const { done, value } = await reader.read();
                if (done) break;
                buffer += decoder.decode(value, { stream: true });
                const lines = buffer.split('\n');
                buffer = lines.pop() || '';
                for (const line of lines) {
                    const trimmed = line.trim();
                    if (!trimmed) continue;
                    let evt;
                    try {
                        evt = JSON.parse(trimmed);
                    } catch {
                        continue;
                    }
                    if (evt.type === 'chunk' && evt.text) {
                        rawStreamText += evt.text;
                        const visible =
                            extractStreamingNarration(rawStreamText) || rawStreamText.trim();
                        replaceOrAppendTurn({
                            user_input: cur,
                            turn: Number.isFinite(turnCount) ? turnCount + 1 : undefined,
                            _pending: true,
                            _isStreaming: true,
                            panels: visible
                                ? [{ type: 'narration', text: visible }]
                                : [],
                        });
                    } else if (evt.type === 'sync_complete' || evt.type === 'error') {
                        applyCompletedTurn(evt);
                    }
                }
            }
        };

        const wantStream = getStreamNarrationEnabled();
        try {
            if (wantStream) {
                try {
                    await runTurnRequest(true);
                } catch (_streamErr) {
                    await runTurnRequest(false);
                }
            } else {
                await runTurnRequest(false);
            }
        } catch (_err) {
            setTurns((prev) => {
                const errTurn = {
                    isError: true,
                    text: "Couldn't reach the API. Is npm start running?",
                    user_input: cur,
                };
                if (streamTurnIndex !== null && streamTurnIndex < prev.length) {
                    const out = [...prev];
                    out[streamTurnIndex] = errTurn;
                    return out;
                }
                return [...prev, errTurn];
            });
        } finally {
            setLoading(false);
        }
    }, [loading, input, sessionId, scene, turnCount]);

    const loadSession = useCallback(async (sid, {
        setIsSetup, setNavActiveView, setMusicPlaybackActive, setWorldName, setUserChar, setUserCharLabel,
        setPersonaId, setSessionLabel, setWorldConfig, setSessionSystems, setUseInventory,
    } = {}) => {
        setLoading(true);
        try {
            const res = await fetch(`${API_BASE}/api/load`, {
                method: 'POST', headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ session_id: sid }),
                signal: AbortSignal.timeout(120000),
            });
            const data = await res.json();
            if (!res.ok || data.status !== 'loaded') {
                onNotify?.(data.detail || data.error || 'Session could not be loaded.', 'error');
            } else {
                try {
                    localStorage.setItem('et_world_selected', '1');
                } catch { /* ignore */ }
                setCharacters(data.characters || []);
                setScene(data.scene || '');
                setTurnCount(data.turn_count || 0);
                setSessionId(sid);
                setTurnLog(data.turn_log || []);
                setWorldState(typeof data.world_state === 'string' ? data.world_state : '');
                if (Array.isArray(data.event_log)) setEventLog(data.event_log);
                if (data.chrono) setChronoState(data.chrono);
                if (data.session_prefs) setSessionPrefs(data.session_prefs);
                if (Array.isArray(data.global_inventory)) setGlobalInventory(data.global_inventory);
                if (data.systems && typeof data.systems === 'object') {
                    setSessionSystems?.(data.systems);
                    if (typeof data.systems.inventory === 'boolean') {
                        setUseInventory?.(data.systems.inventory);
                    }
                }
                if (data.config) setWorldConfig?.(data.config);
                setWorldName?.(data.metadata?.world || '');
                setChatMode(String(data.metadata?.chat_mode || '').trim());
                setTargetCharacterId(String(data.metadata?.target_character_id || '').trim().toLowerCase());
                setUserChar?.(data.metadata?.user_character || '');
                setUserCharLabel?.(
                    String(
                        data.user_character_label
                        || data.metadata?.user_character_label
                        || '',
                    ).trim(),
                );
                setPersonaId?.(String(data.persona_id || data.metadata?.persona_id || '').trim());
                setSessionLabel?.(data.metadata?.label || '');
                const reconstructed = (data.turn_log || []).map((entry) =>
                    normalizeTurn({ ...entry, user_input: entry.user_input }),
                );
                setTurns(reconstructed);
                setIsSetup?.(true);
                setNavActiveView?.('CHAT');
                setMusicPlaybackActive?.(false);
            }
        } catch {
            onNotify?.('Could not load session.', 'error');
        } finally { setLoading(false); }
    }, [onNotify]);

    const performInit = useCallback(async (e, overrides = {}, {
        worldName, userChar, setupScene, npcList, playMode,
        sessionLabel, tokenEconomyPreset, rpStyle, useInventory, sessionSystems, roster, playProfile,
        setIsSetup, setNavActiveView, setMusicPlaybackActive,
        setWorldName, setUserChar, setUserCharLabel, setPersonaId, setSessionLabel, setWorldConfig, setInitError,
        setSessionSystems, setUseInventory,
    } = {}) => {
        if (e?.preventDefault) e.preventDefault();
        setInitError?.('');
        const skipRosterCheck = Boolean(overrides.skipRosterCheck);
        const w = (overrides.world ?? worldName ?? '').trim().toLowerCase();
        const finalScene = (overrides.scene ?? setupScene ?? '').trim() || 'Open scene';
        const ucRaw = (overrides.user_character ?? userChar ?? '').trim().toLowerCase();
        const npcs = overrides.characters !== undefined ? overrides.characters : (npcList || []);

        if (!skipRosterCheck) {
            if (!w) { setInitError?.('Enter a world id before starting.'); return; }
            if (!(roster || []).length) { setInitError?.('No characters in this world.'); return; }
            if (!ucRaw) { setInitError?.('Choose who you play as.'); return; }
        } else if (!ucRaw) {
            setInitError?.('Pick a player character.'); return;
        }

        if (initAbortRef.current) {
            initAbortRef.current.abort();
        }
        const initAc = new AbortController();
        initAbortRef.current = initAc;
        const { signal, cancel: cancelInitTimer } = initFetchSignal(120000, initAc.signal);

        setLoading(true);
        let entered = false;
        let resolvedScene = finalScene;
        const systemsPayload = {
            ...(sessionSystems && typeof sessionSystems === 'object' ? sessionSystems : {}),
            ...(overrides.systems && typeof overrides.systems === 'object' ? overrides.systems : {}),
        };
        if (typeof useInventory === 'boolean') {
            systemsPayload.inventory = useInventory;
        }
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
                    ...(overrides.starting_scenario
                        ? { starting_scenario: String(overrides.starting_scenario).trim() }
                        : {}),
                    session_label: overrides.session_label !== undefined ? overrides.session_label : sessionLabel || null,
                    token_economy_preset: tokenEconomyPreset && tokenEconomyPreset !== 'off' ? tokenEconomyPreset : null,
                    rp_style: rpStyle,
                    use_inventory: useInventory,
                    ...(Object.keys(systemsPayload).length ? { systems: systemsPayload } : {}),
                    ...((overrides.play_profile || playProfile)
                        ? { play_profile: overrides.play_profile || playProfile }
                        : {}),
                    ...(overrides.persona_only ? { persona_only: true } : {}),
                    ...(overrides.persona_id ? { persona_id: overrides.persona_id } : {}),
                    ...(overrides.user_character_label
                        ? { user_character_label: String(overrides.user_character_label).trim() }
                        : {}),
                    ...(overrides.chat_mode ? { chat_mode: overrides.chat_mode } : {}),
                    ...(overrides.target_character_id ? { target_character_id: overrides.target_character_id } : {}),
                    ...(overrides.target_world_id ? { target_world_id: overrides.target_world_id } : {}),
                    ...(overrides.standalone ? { standalone: true } : {}),
                    ...(overrides.start_chapter_name
                        ? { start_chapter_name: String(overrides.start_chapter_name).trim() }
                        : {}),
                    ...(overrides.chapter_names && typeof overrides.chapter_names === 'object'
                        ? { chapter_names: overrides.chapter_names }
                        : {}),
                }),
                signal,
            });
            if (res.ok) {
                const d = await res.json();
                if (d.characters) setCharacters(d.characters);
                if (d.config) setWorldConfig?.(d.config);
                if (d.turn_count !== undefined) setTurnCount(d.turn_count);
                if (typeof d.world_state === 'string') setWorldState(d.world_state);
                else setWorldState('');
                setChronoState(d.chrono || null);
                if (d.session_prefs) setSessionPrefs(d.session_prefs);
                if (d.systems && typeof d.systems === 'object') {
                    setSessionSystems?.(d.systems);
                    if (typeof d.systems.inventory === 'boolean') {
                        setUseInventory?.(d.systems.inventory);
                    }
                }
                if (d.session_id) {
                    setSessionId(d.session_id);
                    try {
                        localStorage.setItem('ELEPHANTTAVERN_SESSION_ID', d.session_id);
                    } catch {
                        /* ignore */
                    }
                }
                if (typeof d.session_label === 'string' && d.session_label.trim()) {
                    setSessionLabel?.(d.session_label.trim());
                }
                setGlobalInventory(Array.isArray(d.global_inventory) ? d.global_inventory : []);
                const canonWorld = typeof d.metadata?.world === 'string' && d.metadata.world.trim()
                    ? d.metadata.world.trim().toLowerCase()
                    : null;
                setWorldName?.(canonWorld ?? w);
                setChatMode(String(d.metadata?.chat_mode || overrides.chat_mode || '').trim());
                setTargetCharacterId(
                    String(d.metadata?.target_character_id || overrides.target_character_id || '').trim().toLowerCase(),
                );
                setUserChar?.(
                    String(d.metadata?.user_character || ucRaw || '').trim().toLowerCase(),
                );
                setUserCharLabel?.(
                    String(d.user_character_label || d.metadata?.user_character_label || '').trim(),
                );
                setPersonaId?.(
                    String(
                        d.persona_id
                        || d.metadata?.persona_id
                        || overrides.persona_id
                        || '',
                    ).trim(),
                );
                setNavActiveView?.('CHAT');
                const playerLabel = String(
                    d.user_character_label || d.metadata?.user_character_label || '',
                ).trim();
                const targetName = String(d.metadata?.target_character_name || '').trim();
                const rawBt = d.bootstrap_turn && typeof d.bootstrap_turn === 'object' ? d.bootstrap_turn : null;
                const expandedBt = rawBt && Array.isArray(rawBt.panels)
                    ? {
                          ...rawBt,
                          panels: rawBt.panels.map((p) => ({
                              ...p,
                              text: expandDialoguePlaceholders(p.text || '', {
                                  user: playerLabel,
                                  character: p.speaker || targetName,
                              }),
                          })),
                      }
                    : rawBt;
                const bt = expandedBt ? normalizeTurn(expandedBt) : null;
                if (bt && Array.isArray(bt.panels) && bt.panels.length > 0) {
                    setTurns([{ ...bt, bootstrap: true }]);
                    setTurnLog([
                        {
                            turn: 0,
                            user_input: null,
                            panels: bt.panels,
                            scene: bt.scene || resolvedScene,
                            timestamp: new Date().toISOString(),
                            bootstrap: true,
                        },
                    ]);
                } else {
                    setTurns([]);
                    setTurnLog([]);
                }
                if (typeof d.scene === 'string' && d.scene.trim()) {
                    resolvedScene = d.scene.trim();
                }
                setPlayTurnStatusLines([]);
                entered = true;
            } else {
                const t = await res.text();
                let msg;
                try {
                    const j = JSON.parse(t);
                    msg = typeof j.detail === 'string' ? j.detail : (Array.isArray(j.detail) ? j.detail.map(x => x.msg || JSON.stringify(x)).join(' ') : t || `Error ${res.status}`);
                } catch { msg = t || `Error ${res.status}`; }
                if (res.status === 404) setInitError?.(`World '${w}' wasn't found. Check the name or create a new world.`);
                else if (res.status >= 500) setInitError?.('Server error on startup.');
                else setInitError?.(msg || "Couldn't start. Check your world and try again.");
            }
        } catch (err) {
            if (initAbortRef.current !== initAc) return;
            const name = err?.name || '';
            if (name === 'AbortError' || name === 'TimeoutError') {
                setInitError?.('Startup timed out.');
            } else {
                console.error('[performInit]', err);
                setInitError?.("Couldn't reach the backend. Is the server running?");
            }
        } finally {
            cancelInitTimer();
            const stillActive = initAbortRef.current === initAc;
            if (stillActive) initAbortRef.current = null;
            if (stillActive) setLoading(false);
            if (entered) {
                try { localStorage.setItem('et_world_selected', '1'); } catch { /* ignore */ }
                setScene(resolvedScene);
                setIsSetup?.(true);
                setEventLog([]);
                setMusicPlaybackActive?.(false);
            }
        }
    }, []);

    const clearPlayUiState = useCallback(({
        setIsSetup,
        setNavActiveView,
        setMusicPlaybackActive,
        setInitError,
    } = {}, targetView = 'HOME') => {
        setIsSetup?.(false);
        setMusicPlaybackActive?.(false);
        setTurns([]);
        setCharacters([]);
        setScene('');
        setTurnLog([]);
        setEventLog([]);
        setPlayTurnStatusLines([]);
        setSessionId(null);
        setChatMode('');
        setTargetCharacterId('');
        setTurnCount(0);
        setInitError?.('');
        setNavActiveView?.(targetView);
    }, []);

    const parkPlaySession = useCallback(async (callbacks = {}, targetView = 'HOME') => {
        let parkedSid = null;
        try {
            const res = await fetch(`${API_BASE}/api/park`, {
                method: 'POST',
                signal: AbortSignal.timeout(60000),
            });
            if (res.ok) {
                const d = await res.json();
                parkedSid = d.session_id || null;
                if (parkedSid) {
                    try {
                        localStorage.setItem('ELEPHANTTAVERN_SESSION_ID', parkedSid);
                    } catch {
                        /* ignore */
                    }
                }
            }
        } catch {
            /* park failed */
            return { ok: false, session_id: null };
        }
        clearPlayUiState(callbacks, targetView);
        try {
            const listRes = await fetch(`${API_BASE}/api/sessions`);
            if (listRes.ok) {
                const data = await listRes.json();
                setSavedSessions(data.sessions || []);
            }
        } catch {
            /* ignore */
        }
        return { ok: true, session_id: parkedSid };
    }, [clearPlayUiState]);

    const newSimulation = useCallback(async (callbacks = {}, targetView = 'HOME') => {
        try {
            await fetch(`${API_BASE}/api/reset`, { method: 'POST' });
        } catch {
            /* ignore */
        }
        try {
            localStorage.removeItem('ELEPHANTTAVERN_SESSION_ID');
        } catch {
            /* ignore */
        }
        clearPlayUiState(callbacks, targetView);
        fetch(`${API_BASE}/api/sessions`)
            .then((res) => res.json())
            .then((data) => setSavedSessions(data.sessions || []))
            .catch(() => {});
    }, [clearPlayUiState]);

    const regenerateLatestTurn = useCallback(async (opts = {}) => {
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
        const nextUserInput = payload.user_input || turns[latestIdx]?.user_input || '';
        const turnSnapshot = turns[latestIdx];
        setLoading(true);
        setTurns((prev) => {
            const idx = prev.length - 1;
            if (idx < 0) return prev;
            const t = prev[idx];
            const activeIdx = Math.max(
                0,
                Math.min(
                    (Array.isArray(t?.drafts) ? t.drafts.length : 1) - 1,
                    Number(t?.active_draft_index ?? 0) || 0,
                ),
            );
            const cleared = { panels: [], narration_text: '' };
            let next = {
                ...t,
                user_input: nextUserInput,
                _pending: true,
                ...cleared,
            };
            if (Array.isArray(t?.drafts) && t.drafts.length > 0) {
                const drafts = t.drafts.map((d, i) => (i === activeIdx ? { ...d, ...cleared } : d));
                next = withActiveDraftApplied({ ...next, drafts, active_draft_index: activeIdx }, activeIdx);
            }
            const out = [...prev];
            out[idx] = next;
            return out;
        });
        try {
            const res = await fetch(`${API_BASE}/api/turn/regenerate`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify(payload),
                signal: AbortSignal.timeout(180000),
            });
            const data = await res.json().catch(() => ({}));
            if (!res.ok || data.error) {
                if (turnSnapshot) {
                    setTurns((prev) => {
                        const idx = prev.length - 1;
                        if (idx < 0) return prev;
                        const out = [...prev];
                        out[idx] = turnSnapshot;
                        return out;
                    });
                }
                return;
            }
            patchTurnByTurnNumber(data);
        } catch {
            if (turnSnapshot) {
                setTurns((prev) => {
                    const idx = prev.length - 1;
                    if (idx < 0) return prev;
                    const out = [...prev];
                    out[idx] = turnSnapshot;
                    return out;
                });
            }
        } finally {
            setLoading(false);
        }
    }, [loading, turns, patchTurnByTurnNumber]);

    const patchLatestTurn = useCallback(async (patchBody) => {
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
        } catch { /* patch failed */ }
        finally { setDraftBusyTurnIdx(null); }
    }, [loading, turns.length, patchTurnByTurnNumber]);

    const patchTurnAt = useCallback(async (turnIdx, patchBody) => {
        if (loading) return;
        if (turnIdx < 0 || turnIdx >= turns.length) return;
        const target = turns[turnIdx];
        const turnNo = Number(target?.turn ?? target?.turn_count);
        setDraftBusyTurnIdx(turnIdx);
        try {
            const res = await fetch(`${API_BASE}/api/turn/patch_latest`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({
                    ...patchBody,
                    ...(Number.isFinite(turnNo) ? { turn: turnNo } : {}),
                }),
                signal: AbortSignal.timeout(120000),
            });
            const data = await res.json().catch(() => ({}));
            if (!res.ok || data.error) return;
            patchTurnByTurnNumber(data);
        } catch { /* patch failed */ }
        finally { setDraftBusyTurnIdx(null); }
    }, [loading, turns, patchTurnByTurnNumber]);

    const selectDraftAtTurn = useCallback(async (turnIdx, draftIdx) => {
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
        } catch { /* draft select sync failed */ }
        finally { setDraftBusyTurnIdx(null); }
    }, [turns.length, patchTurnByTurnNumber]);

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
        } catch { /* ignore */ }
    }, []);


    const refetchSessions = useCallback(async () => {
        try {
            const res = await fetch(`${API_BASE}/api/sessions`);
            if (!res.ok) return;
            const data = await res.json();
            setSavedSessions(data.sessions || []);
        } catch { /* ignore */ }
    }, []);

    const fetchSessionsOnMount = useCallback(async () => {
        try {
            const res = await fetch(`${API_BASE}/api/sessions`);
            const data = await res.json();
            setSavedSessions(data.sessions || []);
        } catch {
            onNotify?.('Could not fetch saved sessions.', 'error');
        } finally { setSessionsLoaded(true); }
    }, [onNotify]);

    const renameSession = useCallback(async (sid, label) => {
        const trimmed = String(label ?? '').trim();
        try {
            const res = await fetch(`${API_BASE}/api/sessions/${encodeURIComponent(sid)}`, {
                method: 'PATCH',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ label: trimmed }),
            });
            if (!res.ok) return false;
            await refetchSessions();
            return true;
        } catch { return false; }
    }, [refetchSessions]);

    const deleteSession = useCallback(async (sid) => {
        const id = String(sid || '').trim();
        if (!id) return false;
        try {
            const res = await fetch(`${API_BASE}/api/sessions/${encodeURIComponent(id)}`, {
                method: 'DELETE',
            });
            if (!res.ok) return false;
            setSavedSessions((prev) => prev.filter((s) => s.session_id !== id));
            if (id === sessionId) {
                localStorage.removeItem('ELEPHANTTAVERN_SESSION_ID');
            }
            return true;
        } catch {
            return false;
        }
    }, [sessionId]);

    const exportSession = useCallback(async (sid) => {
        const targetSid = sid || sessionId;
        if (!targetSid) {
            onNotify?.('No session selected to export.', 'error');
            return false;
        }
        try {
            const res = await fetch(`${API_BASE}/api/export/${targetSid}`);
            if (!res.ok) {
                const err = await res.json().catch(() => ({}));
                onNotify?.(err.detail || err.error || `Export failed (${res.status})`, 'error');
                return false;
            }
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
            onNotify?.('Session exported.', 'success');
            return true;
        } catch {
            onNotify?.('Export failed.', 'error');
            return false;
        }
    }, [sessionId, onNotify]);

    const importSession = useCallback(async (loadSessionFn) => {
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
                    const listRes = await fetch(`${API_BASE}/api/sessions`);
                    const listData = await listRes.json();
                    setSavedSessions(listData.sessions || []);
                    loadSessionFn?.(result.session_id);
                }
            } catch { /* import failed */ }
        };
        fileInput.click();
    }, []);

    const syncProgression = useCallback(async () => {
        try {
            const res = await fetch(`${API_BASE}/api/sync_progression`, { method: 'POST' });
            return await res.json();
        } catch { /* progression sync failed */ }
    }, []);

    const applyPlayPayload = useCallback(
        (data, sid) => {
            if (!data || typeof data !== 'object') return;
            const resolvedSid = sid || data.session_id;
            setCharacters(data.characters || []);
            setScene(data.scene || '');
            setTurnCount(data.turn_count ?? data.metadata?.turn_count ?? 0);
            if (resolvedSid) {
                setSessionId(resolvedSid);
                try {
                    localStorage.setItem('ELEPHANTTAVERN_SESSION_ID', resolvedSid);
                } catch {
                    /* ignore */
                }
            }
            setWorldState(typeof data.world_state === 'string' ? data.world_state : '');
            if (Array.isArray(data.event_log)) setEventLog(data.event_log);
            if (data.chrono) setChronoState(data.chrono);
            if (data.session_prefs) setSessionPrefs(data.session_prefs);
            if (Array.isArray(data.global_inventory)) setGlobalInventory(data.global_inventory);
            const tl = data.turn_log || [];
            setTurnLog(tl);
            setTurns(tl.map((entry) => normalizeTurn({ ...entry, user_input: entry.user_input })));
            if (data.diagnostics) setLastDiagnostics(data.diagnostics);
            if (data.metadata?.chat_mode) {
                setChatMode(String(data.metadata.chat_mode).trim());
            }
            if (data.metadata?.target_character_id) {
                setTargetCharacterId(String(data.metadata.target_character_id).trim().toLowerCase());
            }
        },
        [normalizeTurn],
    );

    const rewindToTurn = useCallback(
        async (turnNo, { setNavActiveView, setIsSetup, confirm } = {}) => {
            if (loading) return { ok: false, error: 'busy' };
            const n = Number(turnNo);
            if (!Number.isFinite(n) || n < 1) return { ok: false, error: 'invalid_turn' };
            const confirmed = confirm
                ? await confirm({
                    title: `Rewind to turn ${n}?`,
                    message: `Delete turns after ${n}.`,
                    confirmText: 'Rewind',
                    danger: true,
                })
                : window.confirm(`Rewind to turn ${n}? Later turns will be deleted.`);
            if (!confirmed) {
                return { ok: false, cancelled: true };
            }
            setLoading(true);
            try {
                const res = await fetch(`${API_BASE}/api/session/rewind`, {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ turn: n }),
                    signal: AbortSignal.timeout(120000),
                });
                const data = await res.json().catch(() => ({}));
                if (!res.ok) {
                    return {
                        ok: false,
                        error: data.detail || data.error || `HTTP ${res.status}`,
                    };
                }
                applyPlayPayload(data, data.session_id);
                const rewindDraft = userInputFromTurnLog(data.turn_log || [], n);
                setInput(rewindDraft);
                if (rewindDraft) {
                    requestAnimationFrame(() => {
                        document.querySelector('.input-field')?.focus?.();
                    });
                }
                setIsSetup?.(true);
                setNavActiveView?.('CHAT');
                await refetchSessions();
                return { ok: true, rewindDraft };
            } catch {
                return { ok: false, error: 'network' };
            } finally {
                setLoading(false);
            }
        },
        [loading, applyPlayPayload, refetchSessions, setInput],
    );

    const deleteTurn = useCallback(
        async (turnNo, { setNavActiveView, setIsSetup, confirm } = {}) => {
            if (loading) return { ok: false, error: 'busy' };
            const n = Number(turnNo);
            if (!Number.isFinite(n) || n < 1) return { ok: false, error: 'invalid_turn' };
            const target = n - 1;
            const confirmed = confirm
                ? await confirm({
                    title: `Delete turn ${n}?`,
                    message:
                        target === 0
                            ? 'Remove this turn and clear the chat.'
                            : `Remove turn ${n} and everything after it.`,
                    confirmText: 'Delete',
                    danger: true,
                })
                : window.confirm(
                    target === 0
                        ? 'Delete this turn and clear the chat?'
                        : `Delete turn ${n} and later turns?`,
                );
            if (!confirmed) {
                return { ok: false, cancelled: true };
            }
            setLoading(true);
            try {
                const res = await fetch(`${API_BASE}/api/session/rewind`, {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ turn: target }),
                    signal: AbortSignal.timeout(120000),
                });
                const data = await res.json().catch(() => ({}));
                if (!res.ok) {
                    return {
                        ok: false,
                        error: data.detail || data.error || `HTTP ${res.status}`,
                    };
                }
                applyPlayPayload(data, data.session_id);
                const rewindDraft = userInputFromTurnLog(data.turn_log || [], target);
                setInput(rewindDraft);
                if (rewindDraft) {
                    requestAnimationFrame(() => {
                        document.querySelector('.input-field')?.focus?.();
                    });
                }
                setIsSetup?.(true);
                setNavActiveView?.('CHAT');
                await refetchSessions();
                return { ok: true, rewindDraft };
            } catch {
                return { ok: false, error: 'network' };
            } finally {
                setLoading(false);
            }
        },
        [loading, applyPlayPayload, refetchSessions, setInput],
    );

    const branchFromTurn = useCallback(
        async (turnNo, { setNavActiveView, setIsSetup, setSessionLabel, setWorldName, setUserChar, setUserCharLabel, setPersonaId, setWorldConfig, confirm, prompt } = {}) => {
            if (loading) return { ok: false, error: 'busy' };
            const n = Number(turnNo);
            if (!Number.isFinite(n) || n < 1) return { ok: false, error: 'invalid_turn' };
            const confirmed = confirm
                ? await confirm({
                    title: `Branch from turn ${n}?`,
                    message: 'New session from here. Original save stays.',
                    confirmText: 'Create Branch',
                })
                : window.confirm(`Branch from turn ${n}?`);
            if (!confirmed) {
                return { ok: false, cancelled: true };
            }
            let branchLabel = '';
            if (prompt) {
                const raw = await prompt({
                    title: 'Branch name',
                    message: 'Branch label (optional).',
                    placeholder: `Branch @ turn ${n}`,
                    initialValue: '',
                    confirmText: 'Create',
                });
                if (raw === null) return { ok: false, cancelled: true };
                branchLabel = String(raw || '').trim();
            }
            setLoading(true);
            try {
                const res = await fetch(`${API_BASE}/api/session/branch`, {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ turn: n, ...(branchLabel ? { label: branchLabel } : {}) }),
                    signal: AbortSignal.timeout(120000),
                });
                const data = await res.json().catch(() => ({}));
                if (!res.ok) {
                    return {
                        ok: false,
                        error: data.detail || data.error || `HTTP ${res.status}`,
                    };
                }
                applyPlayPayload(data, data.session_id);
                if (data.config) setWorldConfig?.(data.config);
                if (data.metadata?.world) setWorldName?.(data.metadata.world);
                setUserChar?.(data.metadata?.user_character || '');
                setUserCharLabel?.(
                    String(data.user_character_label || data.metadata?.user_character_label || '').trim(),
                );
                setPersonaId?.(String(data.persona_id || data.metadata?.persona_id || '').trim());
                setTargetCharacterId(String(data.metadata?.target_character_id || '').trim().toLowerCase());
                setSessionLabel?.(data.label || data.metadata?.label || '');
                setIsSetup?.(true);
                setNavActiveView?.('CHAT');
                await refetchSessions();
                return { ok: true, session_id: data.session_id };
            } catch {
                return { ok: false, error: 'network' };
            } finally {
                setLoading(false);
            }
        },
        [loading, applyPlayPayload, refetchSessions],
    );

    return {
        turns,
        characters,
        scene,
        input,
        loading,
        turnCount,
        worldState,
        turnLog,
        eventLog,
        lastDiagnostics,
        playTurnStatusLines,
        chronoState,
        sessionPrefs,
        globalInventory,
        sessionId,
        chatMode,
        targetCharacterId,
        savedSessions,
        sessionsLoaded,
        draftBusyTurnIdx,
        latestUserPromptOverrideRef,

        setTurns,
        setCharacters,
        setScene,
        setInput,
        setLoading,
        setTurnCount,
        setWorldState,
        setTurnLog,
        setEventLog,
        setLastDiagnostics,
        setChronoState,
        setSessionPrefs,
        setGlobalInventory,
        setSessionId,
        setChatMode,
        setSavedSessions,
        setSessionsLoaded,

        submitTurn,
        loadSession,
        performInit,
        parkPlaySession,
        newSimulation,
        patchTurnByTurnNumber,
        regenerateLatestTurn,
        patchLatestTurn,
        patchTurnAt,
        selectDraftAtTurn,
        patchCharacter,
        refetchSessions,
        fetchSessionsOnMount,
        renameSession,
        deleteSession,
        exportSession,
        importSession,
        syncProgression,
        rewindToTurn,
        deleteTurn,
        branchFromTurn,

        normalizeTurn,
        withActiveDraftApplied,
    };
}
