import { useState, useCallback, useRef, useEffect, useMemo } from 'react';
import { scoreMusicMood } from '../utils/playPreferences';
import { expandDialoguePlaceholders } from '../utils/dialoguePlaceholders';
import { extractStreamingNarration } from '../utils/streamNarration';
import { getStreamNarrationEnabled, consumeTurnNdjsonStream, applyStreamPhaseToTurn } from '../utils/playStreaming';
import { buildPlayTurnProof, emptyTurnProof, playRailHintsFromDiagnostics } from '../components/play/PlayTurnStatus';
import { normalizeTurn, withActiveDraftApplied } from '../utils/turnDrafts';
import {
    EMPTY_TURN_PAGINATION,
    mergeSlicePagination,
    normalizeTurnPagination,
    prependNormalizedTurns,
} from '../utils/turnPagination';
import { isOocSlashCommand } from '../utils/ooc';
import { useSavedSessionsApi } from './useSavedSessionsApi';
import { useTimelineOps } from './useTimelineOps';

import { API_BASE } from '../utils/apiBase';
import { describeApiError, errorFromResponseBody, isUserAbortError, shouldRetryRegenAsJson } from '../utils/apiError';
import {
    ANALYST_POLL_MAX_WALL_MS,
    isDeferredAnalystDiagnostics,
    liveAnalystStillPending,
    nextAnalystPollDelayMs,
} from '../utils/analystPending';
import {
    captureScrollAnchor,
    restoreScrollAnchor,
} from '../utils/scrollAnchor';

/** AbortSignal helper with timeout + optional parent abort linkage. */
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

function isMechanicalSlashCommand(text) {
    const t = String(text || '').trim();
    if (!t.startsWith('/')) return false;
    return !isOocSlashCommand(t);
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
    const [generating, setGenerating] = useState(false);
    const [turnCount, setTurnCount] = useState(0);
    const [worldState, setWorldState] = useState('');
    const [pinnedMessages, setPinnedMessages] = useState([]);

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
    const [chatMode, setChatMode] = useState('');
    const [targetCharacterId, setTargetCharacterId] = useState('');
    const [savedSessions, setSavedSessions] = useState([]);
    const [sessionsLoaded, setSessionsLoaded] = useState(false);

    const [draftBusyTurnIdx, setDraftBusyTurnIdx] = useState(null);
    const latestUserPromptOverrideRef = useRef(null);
    const initAbortRef = useRef(null);
    const turnAbortRef = useRef(null);
    const suggestAbortRef = useRef(null);
    const lastSuggestionRef = useRef('');
    const avoidedSuggestionsRef = useRef([]);
    const suggestInFlightRef = useRef(false);
    const [suggesting, setSuggesting] = useState(false);
    const turnReqGenRef = useRef(0);
    const analystPollRef = useRef(null);
    const analystPollGenRef = useRef(0);
    const patchTurnByTurnNumberRef = useRef(null);
    const [analystPending, setAnalystPending] = useState(false);
    const regenInFlightRef = useRef(false);

    const abortTurnRequest = useCallback(() => {
        turnAbortRef.current?.abort();
    }, []);

    const abortSuggestRequest = useCallback(() => {
        suggestAbortRef.current?.abort();
        suggestAbortRef.current = null;
        suggestInFlightRef.current = false;
        setSuggesting(false);
    }, []);

    const supersedeTurnRequest = useCallback(() => {
        abortTurnRequest();
        abortSuggestRequest();
        turnAbortRef.current = null;
        turnReqGenRef.current += 1;
        setGenerating(false);
    }, [abortTurnRequest, abortSuggestRequest]);

    const beginTurnRequest = useCallback(() => {
        abortTurnRequest();
        abortSuggestRequest();
        const ac = new AbortController();
        turnAbortRef.current = ac;
        const gen = ++turnReqGenRef.current;
        setGenerating(true);
        const handle = initFetchSignal(180000, ac.signal);
        return {
            signal: handle.signal,
            isCurrent: () => turnReqGenRef.current === gen,
            dispose: () => {
                handle.cancel();
                if (turnAbortRef.current === ac) turnAbortRef.current = null;
                if (turnReqGenRef.current === gen) setGenerating(false);
            },
        };
    }, [abortTurnRequest, abortSuggestRequest]);

    const stopTurn = useCallback(() => {
        turnAbortRef.current?.abort();
    }, []);

    const stopSuggest = useCallback(() => {
        abortSuggestRequest();
    }, [abortSuggestRequest]);

    useEffect(() => () => {
        turnAbortRef.current?.abort();
        suggestAbortRef.current?.abort();
    }, []);

    const clearAnalystPoll = useCallback(() => {
        analystPollGenRef.current += 1;
        if (analystPollRef.current) {
            clearTimeout(analystPollRef.current);
            analystPollRef.current = null;
        }
    }, []);

    const pollSessionLiveAfterAnalyst = useCallback((diagnostics, meta = {}) => {
        if (!isDeferredAnalystDiagnostics(diagnostics)) {
            setAnalystPending(false);
            return;
        }

        clearAnalystPoll();
        const pollGen = analystPollGenRef.current;
        setAnalystPending(true);
        let attempts = 0;
        const maxAttempts = 90;
        const pollStartedAt = Date.now();
        const expectedTurn = Number(meta.turnCount);
        const expectedDraft = Number(meta.draftIndex);
        const userInput = String(meta.userInput || '');

        const stillMine = () => pollGen === analystPollGenRef.current;

        const finishPending = () => {
            if (stillMine()) setAnalystPending(false);
        };

        const schedule = () => {
            if (!stillMine()) return;
            if (Date.now() - pollStartedAt >= ANALYST_POLL_MAX_WALL_MS) {
                if (typeof onNotify === 'function') {
                    onNotify(
                        'World-state update is taking longer than expected; stats may refresh on the next turn.',
                        'info',
                        8000,
                    );
                }
                finishPending();
                return;
            }
            if (attempts >= maxAttempts) {
                finishPending();
                return;
            }
            analystPollRef.current = setTimeout(poll, nextAnalystPollDelayMs(attempts));
        };

        const applyLiveHud = (data, td) => {
            if (Array.isArray(data.characters)) setCharacters(data.characters);
            if (typeof data.scene === 'string' && data.scene.trim()) {
                applySceneFromPayload(data, setScene, setSceneDisplay);
            }
            if (Array.isArray(data.global_inventory)) setGlobalInventory(data.global_inventory);
            if (data.chrono) setChronoState(data.chrono);
            if (typeof data.world_state === 'string') setWorldState(data.world_state);
            applyPlayProjections(data);

            const proofSource = {
                analyst_pipeline: td.analyst_pipeline,
                explicit_time_skip: td.explicit_time_skip ?? diagnostics.explicit_time_skip,
                memory_retrieval: td.memory_retrieval,
                recall: td.recall,
                turn_rail: td.turn_rail,
                deferred_state_merged: td.deferred_state_merged,
            };
            setPlayTurnProof(buildPlayTurnProof(proofSource, { userInput }));

            if (td?.analyst_pipeline || td?.turn_rail || td?.explicit_time_skip || td?.social_take || td?.analyst_skip) {
                setLastDiagnostics((prev) => {
                    const next = {
                        ...(prev && typeof prev === 'object' ? prev : {}),
                        analyst_pipeline: td.analyst_pipeline != null
                            ? td.analyst_pipeline
                            : prev?.analyst_pipeline,
                        turn_rail: td.turn_rail != null ? td.turn_rail : prev?.turn_rail,
                        deferred_state_merged: td.deferred_state_merged != null
                            ? td.deferred_state_merged
                            : prev?.deferred_state_merged,
                        explicit_time_skip: td.explicit_time_skip != null
                            ? td.explicit_time_skip
                            : (prev?.explicit_time_skip ?? diagnostics.explicit_time_skip),
                        memory_retrieval: td.memory_retrieval != null
                            ? td.memory_retrieval
                            : prev?.memory_retrieval,
                        social_take: td.social_take != null ? td.social_take : prev?.social_take,
                        social_stage: td.social_stage != null ? td.social_stage : prev?.social_stage,
                        analyst_skip: td.analyst_skip != null ? td.analyst_skip : prev?.analyst_skip,
                    };
                    bumpPlayRailHints(next);
                    return next;
                });
                const turnNo = Number(data.turn_count);
                setTurns((prev) => {
                    if (!prev.length) return prev;
                    let targetIdx = prev.length - 1;
                    if (Number.isFinite(turnNo)) {
                        const found = prev.findIndex((t) => Number(t?.turn) === turnNo);
                        if (found >= 0) targetIdx = found;
                    }
                    const out = [...prev];
                    const cur = out[targetIdx] || {};
                    const liveDraft = Number(cur.active_draft_index ?? 0);
                    if (Number.isFinite(expectedDraft) && liveDraft !== expectedDraft) {
                        return prev;
                    }
                    const nextDiag = {
                        ...(cur.diagnostics && typeof cur.diagnostics === 'object' ? cur.diagnostics : {}),
                        analyst_pipeline: td.analyst_pipeline ?? cur.diagnostics?.analyst_pipeline,
                        turn_rail: td.turn_rail ?? cur.diagnostics?.turn_rail,
                        deferred_state_merged: td.deferred_state_merged ?? cur.diagnostics?.deferred_state_merged,
                        explicit_time_skip: td.explicit_time_skip
                            ?? cur.diagnostics?.explicit_time_skip
                            ?? diagnostics.explicit_time_skip,
                    };
                    let nextTurn = { ...cur, diagnostics: nextDiag };
                    if (Array.isArray(data.characters)) nextTurn.characters = data.characters;
                    if (typeof data.scene === 'string' && data.scene.trim()) nextTurn.scene = data.scene;
                    if (data.chrono) nextTurn.chrono = data.chrono;
                    if (Array.isArray(cur.drafts) && cur.drafts.length) {
                        const dIdx = Math.max(
                            0,
                            Math.min(cur.drafts.length - 1, Number(cur.active_draft_index ?? 0) || 0),
                        );
                        const drafts = cur.drafts.map((d, i) => (
                            i === dIdx
                                ? {
                                    ...d,
                                    diagnostics: nextDiag,
                                    ...(Array.isArray(data.characters) ? { characters: data.characters } : {}),
                                    ...(typeof data.scene === 'string' && data.scene.trim()
                                        ? { scene: data.scene }
                                        : {}),
                                    ...(data.chrono ? { chrono: data.chrono } : {}),
                                }
                                : d
                        ));
                        nextTurn = withActiveDraftApplied(
                            { ...nextTurn, drafts, active_draft_index: dIdx },
                            dIdx,
                        );
                    }
                    out[targetIdx] = nextTurn;
                    return out;
                });
            }
        };

        const poll = async () => {
            if (!stillMine()) return;
            attempts += 1;
            try {
                const res = await fetch(`${API_BASE}/api/session/live`, {
                    signal: AbortSignal.timeout(8000),
                });
                if (!stillMine()) return;
                if (!res.ok) {
                    schedule();
                    return;
                }
                const data = await res.json();
                if (Number.isFinite(expectedTurn) && Number(data.turn_count) !== expectedTurn) {
                    schedule();
                    return;
                }
                const liveDraft = Number(data.active_draft_index);
                if (Number.isFinite(expectedDraft) && Number.isFinite(liveDraft) && liveDraft !== expectedDraft) {
                    if (liveAnalystStillPending(data)) {
                        schedule();
                        return;
                    }
                    try {
                        const refresh = await fetch(`${API_BASE}/api/turn/latest`, {
                            signal: AbortSignal.timeout(8000),
                        });
                        if (stillMine() && refresh.ok) {
                            const turnPayload = await refresh.json().catch(() => null);
                            if (turnPayload && !turnPayload.error) {
                                patchTurnByTurnNumberRef.current?.(turnPayload);
                            }
                        }
                    } catch { /* background slot refresh */ }
                    finishPending();
                    return;
                }
                if (liveAnalystStillPending(data)) {
                    schedule();
                    return;
                }
                if (!stillMine()) return;
                applyLiveHud(data, data.turn_diagnostics || {});
                const saveFailures = (Array.isArray(data.persist_failures) ? data.persist_failures : [])
                    .filter((f) => !Number.isFinite(expectedTurn) || Number(f?.turn) === expectedTurn);
                if (saveFailures.length && typeof onNotify === 'function') {
                    onNotify("Couldn't save this turn's state to disk.", 'error');
                }
                finishPending();
            } catch {
                if (stillMine()) schedule();
            }
        };

        schedule();
    }, [applyPlayProjections, bumpPlayRailHints, clearAnalystPoll, onNotify, setLastDiagnostics]);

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
        continuation = false,
        user_input: userInputOverride,
    } = {}) => {
        if (e?.preventDefault) e.preventDefault();
        if (loading || turnAbortRef.current) return;
        const isContinuation = Boolean(continuation);
        const cur = isContinuation
            ? ''
            : String(userInputOverride != null ? userInputOverride : inputRef.current).trim();
        if (!isContinuation && !cur) return;
        if (!isContinuation && cur.startsWith('/') && !isMechanicalSlashCommand(cur) && typeof window !== 'undefined') {
            const st = window.SillyTavern;
            const cmdHead = cur.slice(1).trim().split(/\s+/)[0]?.toLowerCase() || '';
            if (cmdHead && st?.slash_commands?.[cmdHead] && typeof st.executeSlashCommandsWithOptions === 'function') {
                setInput('');
                try {
                    const out = await st.executeSlashCommandsWithOptions(cur);
                    if (out?.pipe) onNotify?.(String(out.pipe), 'info');
                } catch (err) {
                    onNotify?.(String(err?.message || err || 'Extension command failed'), 'error');
                }
                return;
            }
        }
        if (turnAbortRef.current) return;
        const turnReq = beginTurnRequest();
        const hadSessionId = Boolean(sessionId);
        setLoading(true);
        setPlayTurnProof(emptyTurnProof());
        clearAnalystPoll();
        setAnalystPending(false);
        // Composer mirrors the chat bubble once send starts; restore only on abort/failure.
        if (!isContinuation) {
            lastSuggestionRef.current = '';
            avoidedSuggestionsRef.current = [];
            setInput('');
        }
        let streamTurnIndex = null;
        const lastBeforeSend = turns[turns.length - 1];
        const reuseLastSlot = Boolean(lastBeforeSend && (lastBeforeSend.isError || lastBeforeSend._pending));
        const sendScrollSnap = reuseLastSlot ? captureScrollAnchor() : null;
        setTurns((prev) => {
            const last = prev[prev.length - 1];
            const reuseLast = Boolean(last && (last.isError || last._pending));
            streamTurnIndex = reuseLast ? prev.length - 1 : prev.length;
            const nextTurn = {
                user_input: isContinuation ? '' : cur,
                continuation: isContinuation,
                turn: Number.isFinite(turnCount)
                    ? turnCount + 1
                    : (reuseLast ? last.turn : prev.length + 1),
                _pending: true,
            };
            const stripped = prev.map((row) => (
                Array.isArray(row?.story_choices) && row.story_choices.length
                    ? { ...row, story_choices: [] }
                    : row
            ));
            if (reuseLast) {
                const out = [...stripped];
                out[streamTurnIndex] = nextTurn;
                return out;
            }
            return [...stripped, nextTurn];
        });
        if (sendScrollSnap) restoreScrollAnchor(sendScrollSnap);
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
            const turnIsContinuation = Boolean(isContinuation || data?.continuation);
            if (data.error) {
                replaceOrAppendTurn({
                    isError: true,
                    text: data.error,
                    user_input: turnIsContinuation ? '' : cur,
                    continuation: turnIsContinuation,
                });
                if (data.diagnostics) setLastDiagnostics(data.diagnostics);
                if (!isContinuation) setInput(cur);
                return;
            }
            if (data.blocked) {
                const normalizedTurn = normalizeTurn({
                    ...data,
                    user_input: turnIsContinuation ? '' : cur,
                    continuation: turnIsContinuation,
                    turn: Number.isFinite(Number(data.turn_count)) ? Number(data.turn_count) : turnCount,
                });
                if (data.diagnostics) setLastDiagnostics(data.diagnostics);
            if (data.characters) setCharacters(data.characters);
            if (data.metadata?.target_character_id) {
                setTargetCharacterId(String(data.metadata.target_character_id).trim().toLowerCase());
            }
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

            const normalizedTurn = normalizeTurn({
                ...data,
                continuation: turnIsContinuation || data.continuation,
            });
            if (data.chrono) setChronoState(data.chrono);
            if (data.session_prefs) setSessionPrefs(data.session_prefs);
            if (Array.isArray(data.global_inventory)) {
                setGlobalInventory(data.global_inventory);
            }
            const isCommand = !turnIsContinuation && isMechanicalSlashCommand(cur);
            if (!normalizedTurn.user_input && !isCommand && !turnIsContinuation) normalizedTurn.user_input = cur;
            if (turnIsContinuation) {
                normalizedTurn.user_input = '';
                normalizedTurn.continuation = true;
            }
            delete normalizedTurn._pending;
            delete normalizedTurn._isStreaming;
            delete normalizedTurn._streamPhase;
            delete normalizedTurn._streamStatus;
            if (isCommand) {
                setTurns((prev) => {
                    if (streamTurnIndex !== null && streamTurnIndex < prev.length) {
                        return prev.filter((_, i) => i !== streamTurnIndex);
                    }
                    return prev;
                });
                const cmdMsg = (data.panels || [])
                    .map((p) => (p && typeof p.text === 'string' ? p.text.trim() : ''))
                    .filter(Boolean)
                    .join(' ');
                if (cmdMsg) onNotify?.(cmdMsg, 'info');
            } else {
                replaceOrAppendTurn(normalizedTurn);
            }
            if (!isCommand && typeof window !== "undefined") {
                window.dispatchEvent(new CustomEvent("et-st-narration-done"));
            }
            if (!isCommand && !data.blocked) {
                void refreshStoryChoicesRef.current();
            }
            applyPlayProjections(data);
            if (data.diagnostics) {
                setLastDiagnostics(data.diagnostics);
                setPlayTurnProof(buildPlayTurnProof(data.diagnostics, { userInput: cur }));
                bumpPlayRailHints(data.diagnostics);
                pollSessionLiveAfterAnalyst(data.diagnostics, {
                    turnCount: data.turn_count,
                    userInput: cur,
                    draftIndex: data.active_draft_index,
                });
            }
            const analystDeferred = isDeferredAnalystDiagnostics(data.diagnostics);
            setAnalystPending(analystDeferred);
            if (Array.isArray(data.characters)) {
                setCharacters(data.characters);
            }
            if (data.metadata?.target_character_id) {
                setTargetCharacterId(String(data.metadata.target_character_id).trim().toLowerCase());
            }
            if (data.scene) applySceneFromPayload(data, setScene, setSceneDisplay);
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

            if (!isCommand) {
                setTurnLog((prev) => [
                    ...prev,
                    {
                        turn: data.turn_count || prev.length,
                        user_input: turnIsContinuation ? null : cur,
                        continuation: turnIsContinuation,
                        panels: data.panels || [],
                        scene: data.scene || scene,
                        timestamp: new Date().toISOString(),
                    },
                ]);
            }

            if (isCommand) {
                setShowCommandHelp?.(false);
                setFilteredCommands?.([]);
                setShowParamSuggestions?.(false);
                setParameterSuggestions?.([]);
            }
            applySmartMusic(data);
        };

        // Shared across the stream attempt and its non-streaming retry: a stream that
        // dies after the server persisted the turn must not apply that turn twice.
        const requestId = (crypto.randomUUID?.() ?? `turn-${Date.now()}-${Math.random()}`);

        const runTurnRequest = async (useStream) => {
            if (typeof window !== 'undefined') {
                window.dispatchEvent(new CustomEvent('et-st-message-sent'));
                const runInterceptors = window.SillyTavern?.runGenerationInterceptors;
                if (typeof runInterceptors === 'function') {
                    await Promise.race([
                        Promise.resolve().then(() => runInterceptors(undefined, 4096, isContinuation ? 'continue' : 'normal')),
                        new Promise((resolve) => setTimeout(resolve, 5000)),
                    ]).catch(() => {});
                }
            }
            const res = await fetch(`${API_BASE}/api/turn`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({
                    user_input: cur,
                    stream: !!useStream,
                    continuation: isContinuation,
                    request_id: requestId,
                }),
                signal: turnReq.signal,
            });
            if (!res.ok) {
                const errBody = await res.json().catch(() => ({}));
                const failure = new Error(errorFromResponseBody(errBody, res.status) || `HTTP ${res.status}`);
                failure.busy = res.status === 409;
                throw failure;
            }
            if (!useStream || !res.body?.getReader) {
                applyCompletedTurn(await res.json());
                return;
            }
            await consumeTurnNdjsonStream(res.body.getReader(), {
                extractStreamingNarration,
                onStreamText: (text) => {
                    setTurns((prev) => {
                        if (streamTurnIndex === null || streamTurnIndex >= prev.length) return prev;
                        const out = [...prev];
                        const prevTurn = out[streamTurnIndex];
                        const phase = prevTurn._streamPhase;
                        const keepPhase = phase === 'dialogue' || phase === 'finalizing';
                        out[streamTurnIndex] = {
                            ...prevTurn,
                            user_input: isContinuation ? '' : cur,
                            continuation: isContinuation,
                            turn: Number.isFinite(turnCount) ? turnCount + 1 : prevTurn.turn,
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
                        if (streamTurnIndex === null || streamTurnIndex >= prev.length) return prev;
                        const out = [...prev];
                        out[streamTurnIndex] = applyStreamPhaseToTurn(out[streamTurnIndex], evt);
                        return out;
                    });
                },
                onStreamClear: () => {
                    setTurns((prev) => {
                        if (streamTurnIndex === null || streamTurnIndex >= prev.length) return prev;
                        const out = [...prev];
                        const prevTurn = out[streamTurnIndex];
                        out[streamTurnIndex] = {
                            ...prevTurn,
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
                        if (streamTurnIndex === null || streamTurnIndex >= prev.length) return prev;
                        const out = [...prev];
                        out[streamTurnIndex] = {
                            ...out[streamTurnIndex],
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
                        if (streamTurnIndex === null || streamTurnIndex >= prev.length) return prev;
                        const out = [...prev];
                        const prevTurn = out[streamTurnIndex];
                        const {
                            _streamPhase: _sp,
                            _streamStatus: _ss,
                            ...rest
                        } = prevTurn;
                        out[streamTurnIndex] = {
                            ...rest,
                            user_input: isContinuation ? '' : cur,
                            continuation: isContinuation,
                            turn: Number.isFinite(turnCount) ? turnCount + 1 : prevTurn.turn,
                            _pending: true,
                            _isStreaming: false,
                            panels,
                            narration_text: narr || prevTurn.narration_text || '',
                        };
                        return out;
                    });
                },
                onComplete: (evt) => applyCompletedTurn(evt),
            });
        };

        const wantStream = getStreamNarrationEnabled();
        try {
            if (wantStream) {
                try {
                    await runTurnRequest(true);
                } catch (streamErr) {
                    if (streamErr?.busy || isUserAbortError(streamErr)) throw streamErr;
                    await runTurnRequest(false);
                }
            } else {
                await runTurnRequest(false);
            }
        } catch (err) {
            if (!turnReq.isCurrent()) return;
            if (isUserAbortError(err)) {
                setTurns((prev) => {
                    if (streamTurnIndex === null || streamTurnIndex >= prev.length) return prev;
                    return prev.filter((_, i) => i !== streamTurnIndex);
                });
                if (!isContinuation) setInput(cur);
                return;
            }
            const busy = Boolean(err?.busy);
            const text = busy
                ? (describeApiError(err, 'That turn is still resolving. Wait for it to finish before sending another.'))
                : describeApiError(
                    err,
                    "Couldn't reach the API. Is the backend running?",
                );
            // Put the line back so the user can edit and retry; regen clears again.
            if (!isContinuation) setInput(cur);
            setTurns((prev) => {
                const errTurn = {
                    isError: true,
                    text,
                    user_input: isContinuation ? '' : cur,
                    continuation: isContinuation,
                };
                if (streamTurnIndex !== null && streamTurnIndex < prev.length) {
                    const out = [...prev];
                    out[streamTurnIndex] = errTurn;
                    return out;
                }
                return [...prev, errTurn];
            });
        } finally {
            turnReq.dispose();
            if (turnReq.isCurrent()) setLoading(false);
        }
    }, [loading, sessionId, scene, turnCount, turns, bumpPlayRailHints, clearAnalystPoll, pollSessionLiveAfterAnalyst, beginTurnRequest]);

    const canContinueScene = useMemo(() => {
        if (loading) return false;
        for (let i = turns.length - 1; i >= 0; i -= 1) {
            const last = turns[i];
            if (last?.diagnostics?.command_mode) continue;
            if (!last || last._pending || last.isError) return false;
            const panels = last.panels || [];
            return panels.length > 0 || Boolean(String(last.narration_text || '').trim());
        }
        return false;
    }, [turns, loading]);

    const continueScene = useCallback(async (e, ui = {}) => {
        await submitTurn(e, { ...ui, continuation: true });
    }, [submitTurn]);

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
                if (typeof window !== 'undefined') {
                    window.dispatchEvent(new CustomEvent('et-st-chat-changed'));
                }
                try {
                    const live = await fetch(`${API_BASE}/api/session/live`);
                    if (live.ok) {
                        const liveData = await live.json();
                        applyPlayProjections(liveData);
                    }
                } catch { /* HUD snapshot is optional after load */ }
            }
        } catch {
            onNotify?.('Could not load session.', 'error');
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
            if (!w) { setInitError?.('Enter a world id before starting.'); return; }
            if (!(roster || []).length) { setInitError?.('No characters in this world.'); return; }
            if (!ucRaw) { setInitError?.('Choose who you play as.'); return; }
        } else if (!ucRaw) {
            setInitError?.('Pick a player character.'); return;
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
                    if (live.ok) applyPlayProjections(await live.json());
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
    }, [clearPlayUiState, supersedeTurnRequest]);

    const newSimulation = useCallback(async (callbacks = {}, targetView = 'HOME') => {
        supersedeTurnRequest();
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
        const nextUserInput = payload.user_input || turns[latestIdx]?.user_input || '';
        const turnSnapshot = turns[latestIdx];

        // Message already lives on the turn bubble — don't leave a duplicate in the composer
        // (common after a failed send that restored the draft for editing).
        latestUserPromptOverrideRef.current = null;
        lastSuggestionRef.current = '';
        avoidedSuggestionsRef.current = [];
        setInput('');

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
            const cleared = { panels: [], narration_text: '' };
            let next = {
                ...t,
                user_input: nextUserInput,
                _pending: true,
                providerError: undefined,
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
        restoreScrollAnchor(regenScrollSnap);
        try {
            const wantStream = getStreamNarrationEnabled();
            const runRegen = async (useStream) => {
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
        } catch (err) {
            if (!turnReq.isCurrent()) return;
            if (isUserAbortError(err) || err?.busy) {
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
            const detail = describeApiError(err, 'Regenerate failed.');
            if (turnSnapshot) {
                setTurns((prev) => {
                    const idx = prev.length - 1;
                    if (idx < 0) return prev;
                    const out = [...prev];
                    out[idx] = { ...turnSnapshot, providerError: detail };
                    return out;
                });
            }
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
    ]);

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
                signal: AbortSignal.timeout(30000),
            });
            const data = await res.json().catch(() => ({}));
            if (!res.ok || data.error) return;
            patchTurnByTurnNumber(data);
            if (typeof window !== 'undefined') {
                window.dispatchEvent(new CustomEvent('et-st-message-edited'));
            }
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
                signal: AbortSignal.timeout(30000),
            });
            const data = await res.json().catch(() => ({}));
            if (!res.ok || data.error) return;
            patchTurnByTurnNumber(data);
            if (typeof window !== 'undefined') {
                window.dispatchEvent(new CustomEvent('et-st-message-edited'));
            }
        } catch { /* patch failed */ }
        finally { setDraftBusyTurnIdx(null); }
    }, [loading, turns, patchTurnByTurnNumber]);

    const selectDraftAtTurn = useCallback(async (turnIdx, draftIdx) => {
        if (turnIdx < 0) return;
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
            if (!res.ok || data.error) return;
            patchTurnByTurnNumber(data);
            if (typeof window !== 'undefined') {
                window.dispatchEvent(new CustomEvent('et-st-message-swiped'));
            }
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
        } catch { /* draft select sync failed */ }
        finally { setDraftBusyTurnIdx(null); }
    }, [turns.length, patchTurnByTurnNumber, bumpPlayRailHints, pollSessionLiveAfterAnalyst, clearAnalystPoll]);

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
            if (!res.ok) return;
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
        } catch {
            /* choices are optional */
        } finally {
            setChoicesBusy(false);
        }
    }, []);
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
            if (!res.ok) return;
            const d = await res.json();
            if (d.characters) setCharacters(d.characters);
            if (typeof d.world_state === 'string') setWorldState(d.world_state);
            mirrorLiveOntoActiveDraft({
                characters: d.characters,
                world_state: d.world_state,
            });
        } catch { /* ignore */ }
    }, [mirrorLiveOntoActiveDraft]);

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
        setInput,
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
