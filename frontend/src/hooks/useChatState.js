import { useState, useCallback, useRef } from 'react';

const API_BASE = 'http://127.0.0.1:8000';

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

/**
 * useChatState — owns all simulation state and API orchestration.
 *
 * Returns:
 *  - Reactive state (turns, characters, scene, loading, etc.)
 *  - Action functions (submitTurn, loadSession, performInit, etc.)
 *  - Setters only for state that UI directly mutates (input, sessionId, etc.)
 */
export function useChatState({ musicCallbacks } = {}) {
    // ── Core simulation state ──────────────────────────────────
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
    const [chronoState, setChronoState] = useState(null);
    const [globalInventory, setGlobalInventory] = useState([]);

    // ── Session state ──────────────────────────────────────────
    const [sessionId, setSessionId] = useState(null);
    const [savedSessions, setSavedSessions] = useState([]);
    const [sessionsLoaded, setSessionsLoaded] = useState(false);

    // ── Draft management ───────────────────────────────────────
    const [draftBusyTurnIdx, setDraftBusyTurnIdx] = useState(null);
    const latestUserPromptOverrideRef = useRef(null);

    // ── Internal helpers ───────────────────────────────────────

    /** Apply a server response onto the latest (or matching) turn in state. */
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
        if (Array.isArray(normalized.global_inventory)) setGlobalInventory(normalized.global_inventory);
    }, []);

    // ── Public action: Submit a turn ───────────────────────────

    const submitTurn = useCallback(async (e, { smartBgm, musicPlaybackActive, musicMeta, currentTrack, setCurrentTrack, setShowCommandHelp, setFilteredCommands, setShowParamSuggestions, setParameterSuggestions } = {}) => {
        if (e?.preventDefault) e.preventDefault();
        if (loading) return;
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
            if (data.error) {
                setTurns(prev => [...prev, { isError: true, text: data.error }]);
                if (data.diagnostics) setLastDiagnostics(data.diagnostics);
            } else if (data.blocked) {
                const normalizedTurn = normalizeTurn({
                    ...data,
                    user_input: cur,
                    turn: Number.isFinite(Number(data.turn_count)) ? Number(data.turn_count) : turnCount,
                });
                if (data.diagnostics) setLastDiagnostics(data.diagnostics);
                if (data.characters) setCharacters(data.characters);
                setTurns(prev => [...prev, normalizedTurn]);
                setTurnLog(prev => [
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
            } else {
                const normalizedTurn = normalizeTurn(data);
                if (data.chrono) setChronoState(data.chrono);
                if (Array.isArray(data.global_inventory)) setGlobalInventory(data.global_inventory);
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
                        fetch(`${API_BASE}/api/sessions`)
                            .then((r) => r.json())
                            .then((d) => setSavedSessions(d.sessions || []))
                            .catch(() => {});
                    }
                }
                if (data.event_log) setEventLog(data.event_log);
                if (typeof data.world_state === 'string') setWorldState(data.world_state);

                setTurnLog(prev => [...prev, {
                    turn: data.turn_count || prev.length,
                    user_input: isCommand ? null : cur,
                    panels: data.panels || [],
                    scene: data.scene || scene,
                    timestamp: new Date().toISOString()
                }]);

                if (isCommand) {
                    setShowCommandHelp?.(false);
                    setFilteredCommands?.([]);
                    setShowParamSuggestions?.(false);
                    setParameterSuggestions?.([]);
                }

                // Smart Music Logic
                if (smartBgm && musicPlaybackActive && data.music_mood && musicMeta && setCurrentTrack) {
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
    }, [loading, input, sessionId, scene, turnCount]);

    // ── Public action: Load a session ──────────────────────────

    const loadSession = useCallback(async (sid, { setIsSetup, setNavActiveView, setMusicPlaybackActive, setWorldName, setUserChar, setSessionLabel, setWorldConfig } = {}) => {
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
                if (Array.isArray(data.global_inventory)) setGlobalInventory(data.global_inventory);
                if (data.config) setWorldConfig?.(data.config);
                setWorldName?.(data.metadata?.world || 'jjk');
                setUserChar?.(data.metadata?.user_character || '');
                setSessionLabel?.(data.metadata?.label || '');
                const reconstructed = (data.turn_log || []).map((entry) =>
                    normalizeTurn({ ...entry, user_input: entry.user_input }),
                );
                setTurns(reconstructed);
                setIsSetup?.(true);
                setNavActiveView?.('CHAT');
                setMusicPlaybackActive?.(false);
            }
        } catch { /* session load failed */ }
        finally { setLoading(false); }
    }, []);

    // ── Public action: Initialize a new world ──────────────────

    const performInit = useCallback(async (e, overrides = {}, {
        worldName, userChar, setupScene, npcList, playMode,
        sessionLabel, tokenEconomyPreset, rpStyle, useInventory, roster,
        setIsSetup, setSetupRoute, setNavActiveView, setMusicPlaybackActive,
        setWorldName, setUserChar, setWorldConfig, setInitError,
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
            if (!(roster || []).length) { setInitError?.('This world has no characters yet. Add one before starting.'); return; }
            if (!ucRaw) { setInitError?.('Choose who you play as.'); return; }
        } else if (!ucRaw) {
            setInitError?.('Could not determine which character you play. Try importing again.'); return;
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
                    session_label: overrides.session_label !== undefined ? overrides.session_label : sessionLabel || null,
                    token_economy_preset: tokenEconomyPreset && tokenEconomyPreset !== 'off' ? tokenEconomyPreset : null,
                    rp_style: rpStyle,
                    use_inventory: useInventory,
                    ...(overrides.persona_only ? { persona_only: true } : {}),
                    ...(overrides.persona_id ? { persona_id: overrides.persona_id } : {}),
                    ...(overrides.chat_mode ? { chat_mode: overrides.chat_mode } : {}),
                    ...(overrides.target_character_id ? { target_character_id: overrides.target_character_id } : {}),
                    ...(overrides.target_world_id ? { target_world_id: overrides.target_world_id } : {}),
                    ...(overrides.standalone ? { standalone: true } : {}),
                }),
                signal: AbortSignal.timeout(120000),
            });
            if (res.ok) {
                const d = await res.json();
                if (d.characters) setCharacters(d.characters);
                if (d.config) setWorldConfig?.(d.config);
                if (d.turn_count !== undefined) setTurnCount(d.turn_count);
                if (typeof d.world_state === 'string') setWorldState(d.world_state);
                else setWorldState('');
                setChronoState(d.chrono || null);
                setGlobalInventory(Array.isArray(d.global_inventory) ? d.global_inventory : []);
                const canonWorld = typeof d.metadata?.world === 'string' && d.metadata.world.trim()
                    ? d.metadata.world.trim().toLowerCase()
                    : null;
                setWorldName?.(canonWorld ?? w);
                setUserChar?.(ucRaw);
                setNavActiveView?.('CHAT');
                const bt = d.bootstrap_turn && typeof d.bootstrap_turn === 'object' ? normalizeTurn(d.bootstrap_turn) : null;
                if (bt && Array.isArray(bt.panels) && bt.panels.length > 0) {
                    setTurns([bt]);
                    setTurnLog([
                        {
                            turn: 0,
                            user_input: null,
                            panels: bt.panels,
                            scene: bt.scene || finalScene,
                            timestamp: new Date().toISOString(),
                            bootstrap: true,
                        },
                    ]);
                } else {
                    setTurns([]);
                    setTurnLog([]);
                }
                entered = true;
            } else {
                const t = await res.text();
                let msg;
                try {
                    const j = JSON.parse(t);
                    msg = typeof j.detail === 'string' ? j.detail : (Array.isArray(j.detail) ? j.detail.map(x => x.msg || JSON.stringify(x)).join(' ') : t || `Error ${res.status}`);
                } catch { msg = t || `Error ${res.status}`; }
                if (res.status === 404) setInitError?.(`World '${w}' wasn't found. Check the name or create a new world.`);
                else if (res.status >= 500) setInitError?.('Something went wrong on startup. Try again or check the server.');
                else setInitError?.(msg || "Couldn't start — check your world name and try again.");
            }
        } catch { setInitError?.("Couldn't reach the backend. Is the server running?"); }
        finally {
            setLoading(false);
            if (entered) {
                try { localStorage.setItem('et_world_selected', '1'); } catch { /* ignore */ }
                setScene(finalScene);
                setIsSetup?.(true);
                setSetupRoute?.('home');
                setEventLog([]);
                setSessionId(null);
                localStorage.removeItem('ELEPHANTTAVERN_SESSION_ID');
                setMusicPlaybackActive?.(false);
            }
        }
    }, []);

    // ── Public action: New simulation (reset) ──────────────────

    const newSimulation = useCallback(async ({ setIsSetup, setSetupRoute, setNavActiveView, setMusicPlaybackActive, setInitError } = {}, targetView = 'HOME') => {
        try { await fetch(`${API_BASE}/api/reset`, { method: 'POST' }); } catch {}
        localStorage.removeItem('ELEPHANTTAVERN_SESSION_ID');
        setIsSetup?.(false);
        setMusicPlaybackActive?.(false);
        setTurns([]);
        setCharacters([]);
        setScene('');
        setTurnLog([]);
        setEventLog([]);
        setSessionId(null);
        setTurnCount(0);
        setInitError?.('');
        setSetupRoute?.('home');
        setNavActiveView?.(targetView);
        fetch(`${API_BASE}/api/sessions`)
            .then(res => res.json())
            .then(data => setSavedSessions(data.sessions || []))
            .catch(() => {});
    }, []);

    // ── Public action: Regenerate latest turn ──────────────────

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
        } catch { /* regen failed */ }
        finally { setDraftBusyTurnIdx(null); }
    }, [loading, turns.length, patchTurnByTurnNumber]);

    // ── Public action: Patch latest turn ───────────────────────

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

    // ── Public action: Select draft at turn ────────────────────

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

    // ── Public action: Patch character stat ─────────────────────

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

    // ── Session CRUD ───────────────────────────────────────────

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
        } catch {}
        finally { setSessionsLoaded(true); }
    }, []);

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
        try {
            await fetch(`${API_BASE}/api/sessions/${sid}`, { method: 'DELETE' });
            setSavedSessions(prev => prev.filter(s => s.session_id !== sid));
            if (sid === sessionId) {
                localStorage.removeItem('ELEPHANTTAVERN_SESSION_ID');
            }
        } catch { /* delete failed */ }
    }, [sessionId]);

    const exportSession = useCallback(async (sid) => {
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
        } catch { /* export failed */ }
    }, [sessionId]);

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

    return {
        // ── State (read) ──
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
        chronoState,
        globalInventory,
        sessionId,
        savedSessions,
        sessionsLoaded,
        draftBusyTurnIdx,
        latestUserPromptOverrideRef,

        // ── Setters (for UI-driven state) ──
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
        setGlobalInventory,
        setSessionId,
        setSavedSessions,
        setSessionsLoaded,

        // ── Actions (API orchestration) ──
        submitTurn,
        loadSession,
        performInit,
        newSimulation,
        patchTurnByTurnNumber,
        regenerateLatestTurn,
        patchLatestTurn,
        selectDraftAtTurn,
        patchCharacter,
        refetchSessions,
        fetchSessionsOnMount,
        renameSession,
        deleteSession,
        exportSession,
        importSession,
        syncProgression,

        // ── Utilities ──
        normalizeTurn,
        withActiveDraftApplied,
    };
}
