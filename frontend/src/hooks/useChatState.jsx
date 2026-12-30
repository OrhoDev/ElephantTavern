import { useState, useCallback, useRef, useEffect, useLayoutEffect } from 'react';
import { expandDialoguePlaceholders } from '../utils/dialoguePlaceholders';
import { extractStreamingNarration } from '../utils/streamNarration';
import { getStreamNarrationEnabled, consumeTurnNdjsonStream, applyStreamPhaseToTurn } from '../utils/playStreaming';
import { buildPlayTurnProof, emptyTurnProof, playRailHintsFromDiagnostics } from '../components/play/PlayTurnStatus';
import { isDeferredAnalystDiagnostics } from '../utils/analystPending';
import { normalizeTurn, withActiveDraftApplied } from '../utils/turnDrafts';
import { useTurnRequest, initFetchSignal } from './useTurnRequest';
import { useDeferredAnalystPoll } from './useDeferredAnalystPoll';
import { useTurnSubmit } from './useTurnSubmit';
import {
    EMPTY_TURN_PAGINATION,
    mergeSlicePagination,
    normalizeTurnPagination,
    prependNormalizedTurns,
} from '../utils/turnPagination';
import { isOocSlashCommand } from '../utils/ooc';
import { useSavedSessionsApi } from './useSavedSessionsApi';
import { useTimelineOps } from './useTimelineOps';
import { readDraft, recoverSentMessage, withoutMessage, writeDraft } from '../utils/composerDrafts';

import { useSession } from '../context/SessionProvider';
import { API_BASE } from '../utils/apiBase';
import { describeApiError, errorFromResponseBody, isUserAbortError, shouldRetryRegenAsJson } from '../utils/apiError';
import {
    captureScrollAnchor,
    restoreScrollAnchor,
} from '../utils/scrollAnchor';

function isMechanicalSlashCommand(text) {
    const t = String(text || '').trim();
    if (!t.startsWith('/')) return false;
    return !isOocSlashCommand(t);
}

/**
 * Write post-undo turn_diagnostics onto the objects the combat meters
 * already read. Replacing the take, or the diagnostics object, makes
 * TurnStateReceipt rebuild its proof and clear the Undone flag.
 */
function overlayLiveDiagnosticsOnTake(turn, liveDiagnostics) {
    if (!turn || typeof turn !== 'object') return false;
    const targets = [];
    const drafts = Array.isArray(turn.drafts) ? turn.drafts : null;
    if (drafts && drafts.length > 0) {
        const raw = Number(turn.active_draft_index ?? 0);
        const draftIdx = Number.isFinite(raw)
            ? Math.max(0, Math.min(drafts.length - 1, raw))
            : 0;
        const draft = drafts[draftIdx];
        if (
            draft
            && typeof draft === 'object'
            && Object.prototype.hasOwnProperty.call(draft, 'diagnostics')
            && draft.diagnostics
            && typeof draft.diagnostics === 'object'
            && !Array.isArray(draft.diagnostics)
        ) {
            targets.push(draft.diagnostics);
        }
    } else if (
        turn.diagnostics
        && typeof turn.diagnostics === 'object'
        && !Array.isArray(turn.diagnostics)
    ) {
        targets.push(turn.diagnostics);
    }
    if (
        drafts
        && drafts.length > 0
        && turn.diagnostics
        && typeof turn.diagnostics === 'object'
        && !Array.isArray(turn.diagnostics)
        && !targets.includes(turn.diagnostics)
    ) {
        targets.push(turn.diagnostics);
    }
    if (!targets.length) return false;
    for (const diag of targets) Object.assign(diag, liveDiagnostics);
    return true;
}

function applySceneFromPayload(data, setScene, setSceneDisplay) {
    if (!data || typeof data !== 'object') return;
    if (typeof data.scene === 'string' && data.scene.trim()) {
        setScene(data.scene);
    }
    if (typeof data.scene_display === 'string' && data.scene_display.trim()) {
        setSceneDisplay(data.scene_display);
    } else if (typeof data.scene === 'string' && data.scene.trim()) {
        setSceneDisplay(data.scene);
    }
}

export function useChatState({
    musicCallbacks: _musicCallbacks,
    onNotify,
    input: controlledInput,
    setInput: controlledSetInput,
    storyChoices = false,
} = {}) {
    const { setWorldConfig } = useSession();
    const [turns, setTurns] = useState([]);
    const [characters, setCharacters] = useState([]);
    const [scene, setScene] = useState('');
    const [sceneDisplay, setSceneDisplay] = useState('');
    const [internalInput, setInternalInput] = useState('');
    const input = controlledInput !== undefined ? controlledInput : internalInput;
    const setInput = controlledSetInput ?? setInternalInput;
    const inputRef = useRef(input);
    inputRef.current = input;
    const storyChoicesRef = useRef(Boolean(storyChoices));
    storyChoicesRef.current = Boolean(storyChoices);
    const refreshStoryChoicesRef = useRef(async () => {});
    const [choicesBusy, setChoicesBusy] = useState(false);
    const [loading, setLoading] = useState(false);
    const [turnCount, setTurnCount] = useState(0);
    const [worldState, setWorldState] = useState('');
    const [pinnedMessages, setPinnedMessages] = useState([]);
    /** Session-local last /good|/bad per turn number (UI highlight only). */
    const [styleFeedbackByTurn, setStyleFeedbackByTurn] = useState({});

    const applyPlayProjections = useCallback((data) => {
        if (!data || typeof data !== 'object') return;
        if (Array.isArray(data.important)) setPinnedMessages(data.important);
    }, []);

    const toggleMessagePin = useCallback(async ({ turn, role, text, pinned }) => {
        try {
            const res = await fetch(`${API_BASE}/api/session/pins`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ turn, role, text, pinned }),
            });
            const data = await res.json().catch(() => ({}));
            if (!res.ok) {
                onNotify?.(data.detail || 'Could not pin that line.', 'error');
                return;
            }
            if (Array.isArray(data.important)) setPinnedMessages(data.important);
        } catch (err) {
            onNotify?.(describeApiError(err, 'Could not pin that line.'), 'error');
        }
    }, [onNotify]);
    const [turnLog, setTurnLog] = useState([]);
    const [turnPagination, setTurnPagination] = useState(EMPTY_TURN_PAGINATION);
    const loadingOlderTurnsRef = useRef(false);
    const [loadingOlderTurns, setLoadingOlderTurns] = useState(false);
    const [eventLog, setEventLog] = useState([]);
    const [lastDiagnostics, setLastDiagnostics] = useState(null);
    const [playTurnProof, setPlayTurnProof] = useState(emptyTurnProof);
    const [playRailHints, setPlayRailHints] = useState({ diagnostics: false, cast: false });
    const playRailHintTimerRef = useRef(null);

    const bumpPlayRailHints = useCallback((diagnostics) => {
        const hints = playRailHintsFromDiagnostics(diagnostics);
        if (!hints.diagnostics && !hints.cast) return;
        setPlayRailHints(hints);
        if (playRailHintTimerRef.current) clearTimeout(playRailHintTimerRef.current);
        playRailHintTimerRef.current = setTimeout(() => {
            setPlayRailHints({ diagnostics: false, cast: false });
            playRailHintTimerRef.current = null;
        }, 2800);
    }, []);

    useEffect(() => () => {
        if (playRailHintTimerRef.current) clearTimeout(playRailHintTimerRef.current);
    }, []);

    const [chronoState, setChronoState] = useState(null);
    const [sessionPrefs, setSessionPrefs] = useState({
        chapters_enabled: true,
        chapter_turns: 20,
        chapter_names: {},
    });
    const [globalInventory, setGlobalInventory] = useState([]);

    const [sessionId, setSessionId] = useState(null);
    const sessionIdRef = useRef(sessionId);
    sessionIdRef.current = sessionId;
    // Composer text belongs to one chat: store it as it changes, swap it when the chat does.
    const draftSessionRef = useRef(sessionId);
    useLayoutEffect(() => {
        const before = draftSessionRef.current;
        if (before === sessionId) {
            writeDraft(sessionId, input);
            return;
        }
        draftSessionRef.current = sessionId;
        // A chat that only now got its id keeps what is already typed.
        const next = readDraft(sessionId) || (before ? '' : inputRef.current);
        writeDraft(sessionId, next);
        setInput(next);
    }, [sessionId, input, setInput]);
    const [chatMode, setChatMode] = useState('');
    const [targetCharacterId, setTargetCharacterId] = useState('');
    const [savedSessions, setSavedSessions] = useState([]);
    const [sessionsLoaded, setSessionsLoaded] = useState(false);

    const [draftBusyTurnIdx, setDraftBusyTurnIdx] = useState(null);
    const latestUserPromptOverrideRef = useRef(null);
    const initAbortRef = useRef(null);
    const suggestAbortRef = useRef(null);
    const lastSuggestionRef = useRef('');
    const avoidedSuggestionsRef = useRef([]);
    const suggestInFlightRef = useRef(false);
    const [suggesting, setSuggesting] = useState(false);
    const patchTurnByTurnNumberRef = useRef(null);
    const regenInFlightRef = useRef(false);

    const abortSuggestRequest = useCallback(() => {
        suggestAbortRef.current?.abort();
        suggestAbortRef.current = null;
        suggestInFlightRef.current = false;
        setSuggesting(false);
    }, []);

    const {
        generating,
        turnAbortRef,
        supersedeTurnRequest,
        beginTurnRequest,
        stopTurn,
    } = useTurnRequest({ abortSuggestRequest });

    const stopSuggest = useCallback(() => {
        abortSuggestRequest();
    }, [abortSuggestRequest]);

    useEffect(() => () => {
        suggestAbortRef.current?.abort();
    }, []);

    const {
        analystPending,
        setAnalystPending,
        clearAnalystPoll,
        pollSessionLiveAfterAnalyst,
    } = useDeferredAnalystPoll({
        onNotify,
        applyPlayProjections,
        bumpPlayRailHints,
        setCharacters,
        setWorldConfig,
        setScene,
        setSceneDisplay,
        setGlobalInventory,
        setChronoState,
        setWorldState,
        setPlayTurnProof,
        setLastDiagnostics,
        setTurns,
        patchTurnByTurnNumberRef,
    });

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
            delete merged._requestId;
            delete merged._isStreaming;
            delete merged._streamPhase;
            delete merged._streamStatus;
            delete merged.providerError;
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
        applyPlayProjections(normalized);
        // Sync vitals/energy/cooldowns/inventory are already on the payload (Python
        // math + draft slot). Apply them even while the analyst is deferred — otherwise
        // regen keeps the previous draft's HP while combat diagnostics flip immediately.
        if (normalized.characters) setCharacters(normalized.characters);
        if (normalized.config && typeof normalized.config === 'object') setWorldConfig?.(normalized.config);
        if (normalized.scene) applySceneFromPayload(normalized, setScene, setSceneDisplay);
        if (normalized.turn_count !== undefined) setTurnCount(normalized.turn_count);
        if (normalized.session_id) setSessionId(normalized.session_id);
        if (Array.isArray(normalized.event_log)) setEventLog(normalized.event_log);
        if (typeof normalized.world_state === 'string') setWorldState(normalized.world_state);
        if (normalized.chrono) setChronoState(normalized.chrono);
        if (normalized.session_prefs) setSessionPrefs(normalized.session_prefs);
        if (Array.isArray(normalized.global_inventory)) {
            setGlobalInventory(normalized.global_inventory);
        }
    }, []);
    patchTurnByTurnNumberRef.current = patchTurnByTurnNumber;


    const { submitTurn, continueScene, canContinueScene } = useTurnSubmit({
        onNotify,
        loading,
        setLoading,
        sessionId,
        sessionIdRef,
        scene,
        turnCount,
        turns,
        turnAbortRef,
        beginTurnRequest,
        clearAnalystPoll,
        pollSessionLiveAfterAnalyst,
        setAnalystPending,
        bumpPlayRailHints,
        applyPlayProjections,
        setPlayTurnProof,
        setLastDiagnostics,
        setTurns,
        setTurnLog,
        setInput,
        inputRef,
        setCharacters,
        setWorldConfig,
        setTargetCharacterId,
        setScene,
        setSceneDisplay,
        setChronoState,
        setSessionPrefs,
        setGlobalInventory,
        setTurnCount,
        setSessionId,
        setEventLog,
        setWorldState,
        setSavedSessions,
        refreshStoryChoicesRef,
        lastSuggestionRef,
        avoidedSuggestionsRef,
    });

    const rateNarrationStyle = useCallback(async ({ sentiment, turn }) => {
        const kind = sentiment === 'bad' ? 'bad' : 'good';
        const turnNo = Number(turn);
        if (!Number.isFinite(turnNo) || turnNo < 0 || loading) return;
        const prevKind = styleFeedbackByTurn?.[turnNo];
        const undo = prevKind === kind;
        setStyleFeedbackByTurn((prev) => {
            const next = { ...prev };
            if (undo) delete next[turnNo];
            else next[turnNo] = kind;
            return next;
        });
        try {
            const cmd = undo ? `/${kind} ${turnNo} undo` : `/${kind} ${turnNo}`;
            await submitTurn(null, { user_input: cmd, quiet: true });
        } catch (err) {
            setStyleFeedbackByTurn((prev) => {
                const next = { ...prev };
                if (undo) next[turnNo] = kind;
                else if (prevKind) next[turnNo] = prevKind;
                else delete next[turnNo];
                return next;
            });
            if (!isUserAbortError(err)) onNotify?.(describeApiError(err, 'Could not save style feedback.'), 'error');
        }
    }, [loading, submitTurn, onNotify, styleFeedbackByTurn]);

    const suggestReply = useCallback(async () => {
        if (loading || generating || suggestInFlightRef.current) return;
        if (!sessionId) {
            onNotify?.('Start a chat first.', 'info');
            return;
        }
        const rawDraft = String(inputRef.current || '');
        const cur = rawDraft.trim();
        const lastFilled = String(lastSuggestionRef.current || '').trim();
        const reroll = Boolean(lastFilled && cur === lastFilled);
        const draft = reroll ? '' : rawDraft;
        if (isMechanicalSlashCommand(draft)) {
            onNotify?.('Clear the slash command before asking for a suggested line.', 'info');
            return;
        }
        const priorAvoid = Array.isArray(avoidedSuggestionsRef.current)
            ? avoidedSuggestionsRef.current.filter(Boolean)
            : [];
        const avoid = reroll
            ? [...priorAvoid, lastFilled].filter((line, i, all) => (
                line && all.findIndex((other) => other === line) === i
            )).slice(-8)
            : [];
        const ac = new AbortController();
        suggestAbortRef.current = ac;
        suggestInFlightRef.current = true;
        setSuggesting(true);
        try {
            const res = await fetch(`${API_BASE}/api/turn/suggest`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ draft, avoid }),
                signal: ac.signal,
            });
            const data = await res.json().catch(() => ({}));
            if (ac.signal.aborted) return;
            if (!res.ok) {
                const err = new Error(errorFromResponseBody(data, res.status) || 'Suggest failed');
                if (res.status === 409) err.busy = true;
                throw err;
            }
            const text = String(data.suggestion || '').trim();
            if (!text) {
                onNotify?.('No suggested line this time.', 'info');
                return;
            }
            lastSuggestionRef.current = text;
            avoidedSuggestionsRef.current = avoid;
            setInput(text);
        } catch (err) {
            if (isUserAbortError(err)) return;
            onNotify?.(
                describeApiError(
                    err,
                    err?.busy
                        ? 'Wait for the current turn to finish, then try again.'
                        : 'Could not suggest a reply.',
                ),
                'error',
            );
        } finally {
            if (suggestAbortRef.current === ac) suggestAbortRef.current = null;
            suggestInFlightRef.current = false;
            setSuggesting(false);
        }
    }, [loading, generating, onNotify, sessionId]);

    const loadSession = useCallback(async (sid, {
        setIsSetup, setNavActiveView, setMusicPlaybackActive, setWorldName, setUserChar, setUserCharLabel,
        setPersonaId, setSessionLabel, setWorldConfig, setSessionSystems, setUseInventory,
    } = {}) => {
        supersedeTurnRequest();
        setLoading(true);
        clearAnalystPoll();
        setAnalystPending(false);
        setLastDiagnostics(null);
        setPinnedMessages([]);
        setStyleFeedbackByTurn({});
        setPlayTurnProof(emptyTurnProof());
        try {
            const res = await fetch(`${API_BASE}/api/load`, {
                method: 'POST', headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ session_id: sid }),
                signal: AbortSignal.timeout(120000),
            });
            const data = await res.json();
            if (!res.ok || data.status !== 'loaded') {
                onNotify?.(data.detail || data.error || 'Session could not be loaded.', 'error');
                return false;
            } else {
                try {
                    localStorage.setItem('et_world_selected', '1');
                } catch { /* ignore */ }
                setCharacters(data.characters || []);
                applySceneFromPayload(
                    { scene: data.scene || '', scene_display: data.scene_display },
                    setScene,
                    setSceneDisplay,
                );
                setTurnCount(data.turn_count || 0);
                recoverSentMessage(sid, (data.turn_log || []).at(-1)?.user_input);
                setSessionId(sid);
                const indexRows = Array.isArray(data.turn_index) ? data.turn_index : [];
                setTurnLog(indexRows.length ? indexRows : (data.turn_log || []));
                setTurnPagination(normalizeTurnPagination(data.turn_log_pagination));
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
                try {
                    const live = await fetch(`${API_BASE}/api/session/live`);
                    if (live.ok) {
                        const liveData = await live.json();
                        if (Array.isArray(liveData.characters)) setCharacters(liveData.characters);
                        if (liveData.config && typeof liveData.config === 'object') {
                            setWorldConfig?.(liveData.config);
                        }
                        applyPlayProjections(liveData);
                    }
                } catch { /* HUD snapshot is optional after load */ }
                return true;
            }
        } catch {
            onNotify?.('Could not load session.', 'error');
            return false;
        } finally { setLoading(false); }
    }, [applyPlayProjections, onNotify, supersedeTurnRequest]);

    const fetchOlderTurns = useCallback(async () => {
        if (loadingOlderTurnsRef.current || !turnPagination.hasOlder) return false;
        const beforeTurn = turnPagination.firstTurnNo;
        if (!beforeTurn || beforeTurn <= 0) return false;
        loadingOlderTurnsRef.current = true;
        setLoadingOlderTurns(true);
        try {
            const res = await fetch(`${API_BASE}/api/session/turn_slice`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ before_turn: beforeTurn, limit: 30 }),
                signal: AbortSignal.timeout(60000),
            });
            const data = await res.json();
            if (!res.ok || data.status !== 'ok') {
                onNotify?.(data.detail || data.error || 'Could not load older turns.', 'error');
                return false;
            }
            setTurns((prev) => prependNormalizedTurns(prev, data.turns, normalizeTurn));
            setTurnPagination((prev) => mergeSlicePagination(prev, data.pagination));
            return true;
        } catch {
            onNotify?.('Could not load older turns.', 'error');
            return false;
        } finally {
            loadingOlderTurnsRef.current = false;
            setLoadingOlderTurns(false);
        }
    }, [onNotify, turnPagination.firstTurnNo, turnPagination.hasOlder]);

    const performInit = useCallback(async (e, overrides = {}, {
        worldName, userChar, setupScene, npcList, playMode,
        sessionLabel, rpStyle, useInventory, sessionSystems, roster, playProfile,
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
            if (!w) { setInitError?.('Enter a world id before starting.'); return false; }
            if (!(roster || []).length) { setInitError?.('No characters in this world.'); return false; }
            if (!ucRaw) { setInitError?.('Choose who you play as.'); return false; }
        } else if (!ucRaw) {
            setInitError?.('Pick a player character.'); return false;
        }

        if (initAbortRef.current) {
            initAbortRef.current.abort();
        }
        supersedeTurnRequest();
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
                    ...(overrides.starting_opening != null
                        ? { starting_opening: String(overrides.starting_opening).trim() }
                        : {}),
                    ...(overrides.author_note != null
                        ? { author_note: String(overrides.author_note).trim() }
                        : {}),
                    session_label: overrides.session_label !== undefined ? overrides.session_label : sessionLabel || null,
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
                    ...(overrides.chapters_enabled != null
                        ? { chapters_enabled: Boolean(overrides.chapters_enabled) }
                        : {}),
                    ...(overrides.chapter_names && typeof overrides.chapter_names === 'object'
                        ? { chapter_names: overrides.chapter_names }
                        : {}),
                    ...(overrides.start_day != null
                        ? { start_day: Number(overrides.start_day) }
                        : {}),
                    ...(overrides.start_clock_minutes != null
                        ? { start_clock_minutes: Number(overrides.start_clock_minutes) }
                        : {}),
                    ...(overrides.start_weekday != null
                        ? { start_weekday: Number(overrides.start_weekday) }
                        : {}),
                    ...(overrides.weather != null && String(overrides.weather).trim()
                        ? { weather: String(overrides.weather).trim() }
                        : {}),
                    ...(overrides.temp != null && String(overrides.temp).trim()
                        ? { temp: String(overrides.temp).trim() }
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
                applySceneFromPayload(
                    { scene: resolvedScene, scene_display: d.scene_display },
                    setScene,
                    setSceneDisplay,
                );
                setPlayTurnProof(emptyTurnProof());
                setPlayRailHints({ diagnostics: false, cast: false });
                applyPlayProjections(d);
                try {
                    const live = await fetch(`${API_BASE}/api/session/live`);
                    if (live.ok) {
                        const liveData = await live.json();
                        if (Array.isArray(liveData.characters)) setCharacters(liveData.characters);
                        if (liveData.config && typeof liveData.config === 'object') {
                            setWorldConfig?.(liveData.config);
                        }
                        applyPlayProjections(liveData);
                    }
                } catch { /* HUD snapshot is optional after init */ }
                entered = true;
            } else {
                const t = await res.text();
                let msg;
                try {
                    const j = JSON.parse(t);
                    msg = typeof j.detail === 'string' ? j.detail : (Array.isArray(j.detail) ? j.detail.map(x => x.msg || JSON.stringify(x)).join(' ') : t || `Error ${res.status}`);
                } catch { msg = t || `Error ${res.status}`; }
                if (res.status === 404) setInitError?.(`World '${w}' wasn't found. Check the name or create a new world.`);
                else if (res.status >= 500) setInitError?.(msg || 'Server error on startup.');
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
                // scene already applied from payload; keep resolved fallback if init omitted it
                if (resolvedScene) {
                    setScene((prev) => prev || resolvedScene);
                    setSceneDisplay((prev) => prev || resolvedScene);
                }
                setIsSetup?.(true);
                setEventLog([]);
                setMusicPlaybackActive?.(false);
            }
        }
        return entered;
    }, [supersedeTurnRequest]);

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
        setSceneDisplay('');
        setTurnLog([]);
        setTurnPagination(EMPTY_TURN_PAGINATION);
        loadingOlderTurnsRef.current = false;
        setLoadingOlderTurns(false);
        setEventLog([]);
        setPlayTurnProof(emptyTurnProof());
        setPlayRailHints({ diagnostics: false, cast: false });
        setLastDiagnostics(null);
        setPinnedMessages([]);
        setStyleFeedbackByTurn({});
        setAnalystPending(false);
        clearAnalystPoll();
        setSessionId(null);
        setChatMode('');
        setTargetCharacterId('');
        setTurnCount(0);
        setInitError?.('');
        setNavActiveView?.(targetView);
    }, []);

    const parkPlaySession = useCallback(async (callbacks = {}, targetView = 'HOME') => {
        supersedeTurnRequest();
        let parkedSid = null;
        try {
            const res = await fetch(`${API_BASE}/api/park`, {
                method: 'POST',
                signal: AbortSignal.timeout(60000),
            });
            const data = await res.json().catch(() => ({}));
            if (!res.ok || (data.status !== 'parked' && data.status !== 'no_session')) {
                onNotify?.(errorFromResponseBody(data, res.status) || 'Could not save the session', 'error');
                return { ok: false, session_id: null };
            }
            if (data.status === 'no_session') {
                return { ok: true, session_id: null };
            }
            parkedSid = data.session_id || null;
            if (parkedSid) {
                try {
                    localStorage.setItem('ELEPHANTTAVERN_SESSION_ID', parkedSid);
                } catch {
                    /* ignore */
                }
            }
        } catch (err) {
            onNotify?.(describeApiError(err, 'Could not save the session'), 'error');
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
    }, [clearPlayUiState, onNotify, supersedeTurnRequest]);

    const newSimulation = useCallback(async (callbacks = {}, targetView = 'HOME') => {
        supersedeTurnRequest();
        try {
            const res = await fetch(`${API_BASE}/api/reset`, { method: 'POST' });
            if (!res.ok) return { ok: false, session_id: null };
        } catch {
            return { ok: false, session_id: null };
        }
        try {
            localStorage.removeItem('ELEPHANTTAVERN_SESSION_ID');
        } catch {
            /* ignore */
        }
        clearPlayUiState(callbacks, targetView);
        try {
            const listRes = await fetch(`${API_BASE}/api/sessions`);
            if (listRes.ok) {
                const data = await listRes.json();
                setSavedSessions(data.sessions || []);
            }
        } catch {
            /* the reset already landed */
        }
        return { ok: true, session_id: null };
    }, [clearPlayUiState, supersedeTurnRequest]);

    const regenerateLatestTurn = useCallback(async (opts = {}) => {
        if (loading || regenInFlightRef.current) return;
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
        const note = String(opts?.note || '').trim();
        if (note) payload.note = note;
        const nextUserInput = payload.user_input || turns[latestIdx]?.user_input || '';
        const turnSnapshot = turns[latestIdx];

        // Message already lives on the turn bubble — don't leave a duplicate in the composer
        // (common after a failed send that restored the draft for editing).
        latestUserPromptOverrideRef.current = null;
        lastSuggestionRef.current = '';
        avoidedSuggestionsRef.current = [];
        setInput(withoutMessage(inputRef.current, nextUserInput));

        // Failed turns were never persisted server-side — retry via a fresh /turn.
        // Keep the error slot until submitTurn replaces it; do not slice first or
        // an empty composer makes the previous turn look like the current one.
        if (turnSnapshot?.isError) {
            regenInFlightRef.current = true;
            try {
                await submitTurn(null, {
                    user_input: nextUserInput || '',
                    continuation: Boolean(turnSnapshot.continuation),
                });
            } finally {
                regenInFlightRef.current = false;
            }
            return;
        }

        regenInFlightRef.current = true;
        const turnReq = beginTurnRequest();
        const regenId = `regen-${Date.now()}-${Math.random()}`;
        setLoading(true);
        setPlayTurnProof(emptyTurnProof());
        clearAnalystPoll();
        setAnalystPending(false);
        const regenScrollSnap = captureScrollAnchor();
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
            const stripPlaceReceipt = (row) => {
                if (!row || typeof row !== 'object') return row;
                const nextRow = { ...row, panels: [], narration_text: '' };
                if (nextRow.diagnostics && typeof nextRow.diagnostics === 'object') {
                    const diag = { ...nextRow.diagnostics };
                    delete diag.scene_move;
                    delete diag.explicit_location_move;
                    nextRow.diagnostics = diag;
                }
                if (nextRow.state_proof && typeof nextRow.state_proof === 'object') {
                    const proof = { ...nextRow.state_proof };
                    delete proof.scene_move;
                    delete proof.explicit_location_move;
                    nextRow.state_proof = proof;
                }
                return nextRow;
            };
            let next = {
                ...stripPlaceReceipt(t),
                user_input: nextUserInput,
                _pending: true,
                _requestId: regenId,
                providerError: undefined,
            };
            if (Array.isArray(t?.drafts) && t.drafts.length > 0) {
                const drafts = t.drafts.map((d, i) => (i === activeIdx ? stripPlaceReceipt(d) : d));
                next = withActiveDraftApplied({ ...next, drafts, active_draft_index: activeIdx }, activeIdx);
            }
            const out = [...prev];
            out[idx] = next;
            return out;
        });
        restoreScrollAnchor(regenScrollSnap);
        try {
            const wantStream = getStreamNarrationEnabled();
            const runRegen = async (useStream) => {
                turnReq.keepAlive();
                const res = await fetch(`${API_BASE}/api/turn/regenerate`, {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ ...payload, stream: !!useStream }),
                    signal: turnReq.signal,
                });
                if (!res.ok) {
                    const data = await res.json().catch(() => ({}));
                    const failure = new Error(errorFromResponseBody(data, res.status) || `HTTP ${res.status}`);
                    failure.busy = res.status === 409;
                    throw failure;
                }
                if (!useStream || !res.body?.getReader) {
                    const data = await res.json().catch(() => ({}));
                    if (data.error) throw new Error(data.error);
                    patchTurnByTurnNumber(data);
                    if (data.diagnostics) {
                        setPlayTurnProof(buildPlayTurnProof(data.diagnostics, { userInput: nextUserInput }));
                        bumpPlayRailHints(data.diagnostics);
                        pollSessionLiveAfterAnalyst(data.diagnostics, {
                            turnCount: data.turn_count ?? turnSnapshot?.turn,
                            userInput: nextUserInput,
                            draftIndex: data.active_draft_index,
                        });
                    }
                    return;
                }
                let completed = false;
                let streamError = null;
                await consumeTurnNdjsonStream(res.body.getReader(), {
                    extractStreamingNarration,
                    onActivity: turnReq.keepAlive,
                    onStreamText: (text) => {
                        setTurns((prev) => {
                            const idx = prev.length - 1;
                            if (idx < 0) return prev;
                            const out = [...prev];
                            const prevTurn = out[idx];
                            const phase = prevTurn._streamPhase;
                            const keepPhase = phase === 'dialogue' || phase === 'finalizing';
                            out[idx] = {
                                ...prevTurn,
                                user_input: nextUserInput,
                                _pending: true,
                                _isStreaming: true,
                                panels: [],
                                narration_text: text,
                                _streamPhase: keepPhase ? phase : 'writing',
                            };
                            return out;
                        });
                    },
                    onStreamPhase: (evt) => {
                        setTurns((prev) => {
                            const idx = prev.length - 1;
                            if (idx < 0) return prev;
                            const out = [...prev];
                            out[idx] = applyStreamPhaseToTurn(out[idx], evt);
                            return out;
                        });
                    },
                    onStreamClear: () => {
                        setTurns((prev) => {
                            const idx = prev.length - 1;
                            if (idx < 0) return prev;
                            const out = [...prev];
                            out[idx] = {
                                ...out[idx],
                                _pending: true,
                                _isStreaming: true,
                                _streamPhase: 'retry',
                                _streamStatus: 'Rewriting narration…',
                            };
                            return out;
                        });
                    },
                    onStatus: (evt) => {
                        const msg = String(evt?.message || '').trim();
                        if (!msg) return;
                        setTurns((prev) => {
                            const idx = prev.length - 1;
                            if (idx < 0) return prev;
                            const out = [...prev];
                            out[idx] = {
                                ...out[idx],
                                _pending: true,
                                _isStreaming: true,
                                _streamStatus: msg,
                            };
                            return out;
                        });
                    },
                    onContentReady: (evt) => {
                        const panels = Array.isArray(evt?.panels) ? evt.panels : [];
                        const narr = String(evt?.narration_text ?? '').trim();
                        setTurns((prev) => {
                            const idx = prev.length - 1;
                            if (idx < 0) return prev;
                            const out = [...prev];
                            const prevTurn = out[idx];
                            const {
                                _streamPhase: _sp,
                                _streamStatus: _ss,
                                ...rest
                            } = prevTurn;
                            out[idx] = {
                                ...rest,
                                user_input: nextUserInput,
                                _pending: true,
                                _isStreaming: false,
                                panels,
                                narration_text: narr || prevTurn.narration_text || '',
                            };
                            return out;
                        });
                    },
                    onComplete: (evt) => {
                        completed = true;
                        if (evt?.error) {
                            streamError = new Error(evt.error);
                            return;
                        }
                        patchTurnByTurnNumber(evt);
                        if (evt?.diagnostics) {
                            setPlayTurnProof(buildPlayTurnProof(evt.diagnostics, { userInput: nextUserInput }));
                            bumpPlayRailHints(evt.diagnostics);
                            pollSessionLiveAfterAnalyst(evt.diagnostics, {
                                turnCount: evt.turn_count ?? turnSnapshot?.turn,
                                userInput: nextUserInput,
                                draftIndex: evt.active_draft_index,
                            });
                        }
                    },
                });
                if (streamError) throw streamError;
                if (!completed) {
                    throw new Error('Regenerate stream ended without a result');
                }
            };

            if (wantStream) {
                try {
                    await runRegen(true);
                } catch (streamErr) {
                    if (streamErr?.busy) throw streamErr;
                    if (!shouldRetryRegenAsJson(streamErr)) throw streamErr;
                    await runRegen(false);
                }
            } else {
                await runRegen(false);
            }
            void refreshStoryChoicesRef.current();
            return true;
        } catch (err) {
            const showOldReply = (extra) => {
                setTurns((prev) => {
                    const idx = prev.length - 1;
                    if (idx < 0 || prev[idx]?._requestId !== regenId) return prev;
                    const out = [...prev];
                    out[idx] = { ...turnSnapshot, ...extra };
                    return out;
                });
            };
            if (!turnReq.isCurrent()) {
                showOldReply();
                return undefined;
            }
            if (isUserAbortError(err)) {
                showOldReply();
            } else if (err?.busy) {
                showOldReply();
                onNotify?.(describeApiError(err, 'Wait for the current turn to finish, then try again.'), 'error');
            } else {
                showOldReply({ providerError: describeApiError(err, 'Regenerate failed.') });
            }
            return false;
        } finally {
            regenInFlightRef.current = false;
            turnReq.dispose();
            if (turnReq.isCurrent()) setLoading(false);
        }
    }, [
        loading,
        turns,
        patchTurnByTurnNumber,
        submitTurn,
        bumpPlayRailHints,
        pollSessionLiveAfterAnalyst,
        clearAnalystPoll,
        beginTurnRequest,
        onNotify,
    ]);

    const patchLatestTurn = useCallback(async (patchBody) => {
        if (loading) return false;
        const latestIdx = turns.length - 1;
        if (latestIdx < 0) return false;
        setDraftBusyTurnIdx(latestIdx);
        try {
            const res = await fetch(`${API_BASE}/api/turn/patch_latest`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify(patchBody),
                signal: AbortSignal.timeout(30000),
            });
            const data = await res.json().catch(() => ({}));
            if (!res.ok || data.error) {
                onNotify?.(errorFromResponseBody(data, res.status) || data.error || 'Could not save that edit.', 'error');
                return false;
            }
            patchTurnByTurnNumber(data);
            return true;
        } catch (err) {
            onNotify?.(describeApiError(err, 'Could not save that edit.'), 'error');
            return false;
        } finally { setDraftBusyTurnIdx(null); }
    }, [loading, turns.length, patchTurnByTurnNumber, onNotify]);

    const patchTurnAt = useCallback(async (turnIdx, patchBody) => {
        if (loading) return false;
        if (turnIdx < 0 || turnIdx >= turns.length) return false;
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
                signal: AbortSignal.timeout(30000),
            });
            const data = await res.json().catch(() => ({}));
            if (!res.ok || data.error) {
                onNotify?.(errorFromResponseBody(data, res.status) || data.error || 'Could not save that edit.', 'error');
                return false;
            }
            patchTurnByTurnNumber(data);
            return true;
        } catch (err) {
            onNotify?.(describeApiError(err, 'Could not save that edit.'), 'error');
            return false;
        } finally { setDraftBusyTurnIdx(null); }
    }, [loading, turns, patchTurnByTurnNumber, onNotify]);

    const selectDraftAtTurn = useCallback(async (turnIdx, draftIdx) => {
        if (turnIdx < 0) return;
        // Read the turn here, not inside the updater: React may run updaters after this
        // function has moved on, and the engine would never hear about the switch.
        const previous = turns[turnIdx];
        if (!previous || !Array.isArray(previous.drafts) || previous.drafts.length === 0) return;
        setTurns((prev) => {
            const target = prev[turnIdx];
            if (!target || !Array.isArray(target.drafts) || target.drafts.length === 0) return prev;
            const out = [...prev];
            out[turnIdx] = withActiveDraftApplied(
                { ...target, providerError: undefined },
                draftIdx,
            );
            return out;
        });
        const latestIdx = turns.length - 1;
        if (turnIdx !== latestIdx) return;
        const restorePrevious = () => {
            setTurns((prev) => {
                if (turnIdx < 0 || turnIdx >= prev.length) return prev;
                const out = [...prev];
                out[turnIdx] = previous;
                return out;
            });
        };
        clearAnalystPoll();
        setAnalystPending(false);
        setDraftBusyTurnIdx(turnIdx);
        try {
            const res = await fetch(`${API_BASE}/api/turn/draft/select`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ draft_index: draftIdx }),
                signal: AbortSignal.timeout(30000),
            });
            const data = await res.json().catch(() => ({}));
            if (!res.ok || data.error) {
                restorePrevious();
                onNotify?.(errorFromResponseBody(data, res.status) || data.error || 'Could not switch drafts.', 'error');
                return;
            }
            patchTurnByTurnNumber(data);
            if (Array.isArray(data.characters)) setCharacters(data.characters);
            if (data.scene) applySceneFromPayload(data, setScene, setSceneDisplay);
            if (data.chrono) setChronoState(data.chrono);
            if (Array.isArray(data.global_inventory)) setGlobalInventory(data.global_inventory);
            if (typeof data.world_state === 'string') setWorldState(data.world_state);
            applyPlayProjections(data);
            const draftUserInput = String(
                data.user_input || turns[turnIdx]?.user_input || '',
            );
            if (data.diagnostics) {
                setPlayTurnProof(buildPlayTurnProof(data.diagnostics, {
                    userInput: draftUserInput,
                }));
                bumpPlayRailHints(data.diagnostics);
            }
            const thisDraftExtracting = Boolean(data.pending_analyst)
                && isDeferredAnalystDiagnostics(data.diagnostics);
            if (thisDraftExtracting) {
                setAnalystPending(true);
                pollSessionLiveAfterAnalyst(data.diagnostics, {
                    turnCount: data.turn_count,
                    userInput: draftUserInput,
                    draftIndex: data.active_draft_index,
                });
            } else {
                setAnalystPending(false);
            }
        } catch (err) {
            restorePrevious();
            onNotify?.(describeApiError(err, 'Could not switch drafts.'), 'error');
        } finally { setDraftBusyTurnIdx(null); }
    }, [turns, patchTurnByTurnNumber, bumpPlayRailHints, pollSessionLiveAfterAnalyst, clearAnalystPoll, onNotify]);

    const refreshStoryChoices = useCallback(async ({ reroll = false } = {}) => {
        if (!storyChoicesRef.current) return;
        setChoicesBusy(true);
        try {
            const res = await fetch(`${API_BASE}/api/turn/choices`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ reroll: Boolean(reroll) }),
            });
            const data = await res.json().catch(() => ({}));
            if (!res.ok) {
                onNotify?.(errorFromResponseBody(data, res.status) || 'Could not save suggested lines', 'error');
                return;
            }
            const choices = Array.isArray(data.choices) ? data.choices : [];
            const turnNo = Number(data.turn);
            setTurns((prev) => {
                if (!prev.length) return prev;
                const out = [...prev];
                let idx = Number.isFinite(turnNo)
                    ? out.findIndex((row) => Number(row?.turn) === turnNo)
                    : -1;
                if (idx < 0) idx = out.length - 1;
                out[idx] = { ...out[idx], story_choices: choices };
                return out;
            });
        } catch (err) {
            onNotify?.(describeApiError(err, 'Could not save suggested lines'), 'error');
        } finally {
            setChoicesBusy(false);
        }
    }, [onNotify]);
    refreshStoryChoicesRef.current = refreshStoryChoices;

    const chooseStoryChoice = useCallback((text) => {
        const line = String(text || '').trim();
        if (!line || loading) return;
        setTurns((prev) => {
            if (!prev.length) return prev;
            const out = [...prev];
            const last = out.length - 1;
            out[last] = { ...out[last], story_choices: [] };
            return out;
        });
        return submitTurn(null, { user_input: line });
    }, [loading, submitTurn]);

    const mirrorLiveOntoActiveDraft = useCallback((patch) => {
        if (!patch || typeof patch !== 'object') return;
        setTurns((prev) => {
            if (!prev.length) return prev;
            const out = [...prev];
            const lastIdx = out.length - 1;
            const turn = out[lastIdx];
            if (!turn || !Array.isArray(turn.drafts) || turn.drafts.length === 0) return prev;
            const dIdx = Math.max(
                0,
                Math.min(turn.drafts.length - 1, Number(turn.active_draft_index ?? 0) || 0),
            );
            const drafts = turn.drafts.map((d, i) => {
                if (i !== dIdx) return d;
                const next = { ...(d || {}) };
                if (typeof patch.scene === 'string') next.scene = patch.scene;
                if (patch.chrono) next.chrono = patch.chrono;
                if (Array.isArray(patch.characters)) next.characters = patch.characters;
                if (typeof patch.world_state === 'string') next.world_state = patch.world_state;
                if (Array.isArray(patch.global_inventory)) next.global_inventory = patch.global_inventory;
                return next;
            });
            return [
                ...out.slice(0, lastIdx),
                withActiveDraftApplied({ ...turn, drafts, active_draft_index: dIdx }, dIdx),
            ];
        });
    }, []);

    const setSceneAndMirrorDraft = useCallback((next) => {
        setScene(next);
        if (typeof next === 'string') mirrorLiveOntoActiveDraft({ scene: next });
    }, [mirrorLiveOntoActiveDraft]);

    const setChronoAndMirrorDraft = useCallback((next) => {
        setChronoState(next);
        if (next && typeof next === 'object') mirrorLiveOntoActiveDraft({ chrono: next });
    }, [mirrorLiveOntoActiveDraft]);

    const patchCharacter = useCallback(async (payload) => {
        try {
            const res = await fetch(`${API_BASE}/api/context/patch_character`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify(payload),
            });
            const d = await res.json().catch(() => ({}));
            if (!res.ok) {
                let err = d.detail || d.error || `Character update failed (${res.status})`;
                if (Array.isArray(err)) err = err.map((row) => row?.msg || row).join('; ');
                else if (err && typeof err === 'object') err = err.msg || JSON.stringify(err);
                if (typeof onNotify === 'function') onNotify(String(err), 'error');
                return;
            }
            if (d.characters) setCharacters(d.characters);
            if (typeof d.world_state === 'string') setWorldState(d.world_state);
            mirrorLiveOntoActiveDraft({
                characters: d.characters,
                world_state: d.world_state,
            });
        } catch (err) {
            if (typeof onNotify === 'function') {
                onNotify(describeApiError(err, 'Character update failed.'), 'error');
            }
        }
    }, [mirrorLiveOntoActiveDraft, onNotify]);

    const godEdit = useCallback(async (ops) => {
        const res = await fetch(`${API_BASE}/api/god/edit`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ ops }),
        });
        const d = await res.json().catch(() => ({}));
        if (!res.ok) {
            let err = d.detail || d.error || `God edit failed (${res.status})`;
            if (Array.isArray(err)) err = err.map((row) => row?.msg || row).join('; ');
            else if (err && typeof err === 'object') err = err.msg || JSON.stringify(err);
            if (typeof onNotify === 'function') onNotify(String(err), 'error');
            return d;
        }
        if (d.characters) setCharacters(d.characters);
        applySceneFromPayload(d, setScene, setSceneDisplay);
        if (d.chrono) setChronoState(d.chrono);
        if (d.session_prefs) setSessionPrefs(d.session_prefs);
        if (typeof d.world_state === 'string') setWorldState(d.world_state);
        mirrorLiveOntoActiveDraft({
            scene: d.scene,
            chrono: d.chrono,
            characters: d.characters,
            world_state: d.world_state,
        });
        return d;
    }, [mirrorLiveOntoActiveDraft, onNotify]);

    /** After receipt Undo: pull live HUD without waiting for the next turn. */
    const refreshLiveHudAfterRevert = useCallback(async () => {
        try {
            const res = await fetch(`${API_BASE}/api/session/live`, {
                signal: AbortSignal.timeout(8000),
            });
            if (!res.ok) return;
            const data = await res.json();
            if (!data || typeof data !== 'object') return;
            if (Array.isArray(data.characters)) setCharacters(data.characters);
            if (data.config && typeof data.config === 'object') setWorldConfig?.(data.config);
            if (typeof data.scene === 'string' && data.scene.trim()) {
                applySceneFromPayload(data, setScene, setSceneDisplay);
            }
            if (Array.isArray(data.global_inventory)) setGlobalInventory(data.global_inventory);
            if (data.chrono) setChronoState(data.chrono);
            if (typeof data.world_state === 'string') setWorldState(data.world_state);
            // Same setters as a committed turn. Omit a missing event_log so a
            // failed or partial payload cannot clear the log.
            if (data.turn_count !== undefined) setTurnCount(data.turn_count);
            if (Array.isArray(data.event_log)) setEventLog(data.event_log);
            const liveDiagnostics = (
                data.diagnostics
                && typeof data.diagnostics === 'object'
                && !Array.isArray(data.diagnostics)
            )
                ? data.diagnostics
                : (
                    data.turn_diagnostics
                    && typeof data.turn_diagnostics === 'object'
                    && !Array.isArray(data.turn_diagnostics)
                        ? data.turn_diagnostics
                        : null
                );
            if (liveDiagnostics) {
                setTurns((prev) => {
                    if (!Array.isArray(prev) || prev.length === 0) return prev;
                    const idx = prev.length - 1;
                    if (!overlayLiveDiagnosticsOnTake(prev[idx], liveDiagnostics)) return prev;
                    return prev.slice();
                });
                setLastDiagnostics(liveDiagnostics);
            }
            applyPlayProjections(data);
            mirrorLiveOntoActiveDraft({
                scene: data.scene,
                chrono: data.chrono,
                characters: data.characters,
                world_state: data.world_state,
                global_inventory: data.global_inventory,
            });
        } catch {
            /* HUD refresh is best-effort after Undo. Leave the previous HUD in place. */
        }
    }, [applyPlayProjections, mirrorLiveOntoActiveDraft, setWorldConfig]);


    const {
        refetchSessions,
        fetchSessionsOnMount,
        renameSession,
        deleteSession,
        exportSession,
        importSession,
    } = useSavedSessionsApi({
        sessionId,
        onNotify,
        setSavedSessions,
        setSessionsLoaded,
    });

    const {
        rewindToTurn,
        deleteTurn,
        branchFromTurn,
    } = useTimelineOps({
        loading,
        setLoading,
        setCharacters,
        setScene,
        setSceneDisplay,
        setTurnCount,
        setSessionId,
        setWorldState,
        setEventLog,
        setChronoState,
        setSessionPrefs,
        setGlobalInventory,
        setTurnLog,
        setTurnPagination,
        setTurns,
        setLastDiagnostics,
        setChatMode,
        setTargetCharacterId,
        refetchSessions,
        clearAnalystPoll,
    });

    return {
        turns,
        characters,
        scene,
        sceneDisplay,
        input,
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
        eventLog,
        lastDiagnostics,
        playTurnProof,
        playRailHints,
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
        setSceneDisplay,
        setSceneAndMirrorDraft,
        setInput,
        setLoading,
        setTurnCount,
        setWorldState,
        setTurnLog,
        setEventLog,
        setLastDiagnostics,
        setChronoState,
        setChronoAndMirrorDraft,
        setSessionPrefs,
        setGlobalInventory,
        setSessionId,
        setChatMode,
        setSavedSessions,
        setSessionsLoaded,

        submitTurn,
        stopTurn,
        suggestReply,
        stopSuggest,
        continueScene,
        canContinueScene,
        refreshStoryChoices,
        chooseStoryChoice,
        choicesBusy,
        loadSession,
        fetchOlderTurns,
        performInit,
        parkPlaySession,
        newSimulation,
        patchTurnByTurnNumber,
        regenerateLatestTurn,
        patchLatestTurn,
        patchTurnAt,
        selectDraftAtTurn,
        patchCharacter,
        godEdit,
        refreshLiveHudAfterRevert,
        refetchSessions,
        fetchSessionsOnMount,
        renameSession,
        deleteSession,
        exportSession,
        importSession,
        rewindToTurn,
        deleteTurn,
        branchFromTurn,

        normalizeTurn,
        withActiveDraftApplied,
    };
}
