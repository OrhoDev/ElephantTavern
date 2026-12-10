import { useCallback, useMemo } from 'react';
import { scoreMusicMood } from '../utils/playPreferences';
import { extractStreamingNarration } from '../utils/streamNarration';
import { getStreamNarrationEnabled, consumeTurnNdjsonStream, applyStreamPhaseToTurn } from '../utils/playStreaming';
import { buildPlayTurnProof, emptyTurnProof } from '../components/play/PlayTurnStatus';
import { slimStateProofFromDiagnostics } from '../components/play/turnProofCopy';
import { normalizeTurn } from '../utils/turnDrafts';
import { isOocSlashCommand } from '../utils/ooc';
import { API_BASE } from '../utils/apiBase';
import { describeApiError, errorFromResponseBody, isUserAbortError } from '../utils/apiError';
import { isDeferredAnalystDiagnostics } from '../utils/analystPending';
import {
    captureScrollAnchor,
    restoreScrollAnchor,
} from '../utils/scrollAnchor';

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

function withStateProof(turn) {
    if (!turn || typeof turn !== 'object') return turn;
    const proof = slimStateProofFromDiagnostics(turn.diagnostics);
    if (!proof && turn.state_proof) return turn;
    if (!proof) return turn;
    const next = { ...turn, state_proof: proof };
    if (Array.isArray(turn.drafts) && turn.drafts.length) {
        next.drafts = turn.drafts.map((d) => {
            if (!d || typeof d !== 'object') return d;
            const draftProof = slimStateProofFromDiagnostics(d.diagnostics);
            // Never fall back to the parent turn proof — that leaks place receipts.
            if (!draftProof) return d;
            return { ...d, state_proof: draftProof };
        });
    }
    return next;
}

function isMechanicalSlashCommand(text) {
    const t = String(text || '').trim();
    if (!t.startsWith('/')) return false;
    return !isOocSlashCommand(t);
}

/**
 * Play turn submit: POST /api/turn, streaming, and completion HUD merge.
 */
export function useTurnSubmit({
    onNotify,
    loading,
    setLoading,
    sessionId,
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
} = {}) {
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
            const stamped = withStateProof(turn);
            setTurns((prev) => {
                if (streamTurnIndex !== null && streamTurnIndex < prev.length) {
                    const out = [...prev];
                    out[streamTurnIndex] = stamped;
                    return out;
                }
                return [...prev, stamped];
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
            const saveFailures = Array.isArray(data?.diagnostics?.persist_failures)
                ? data.diagnostics.persist_failures
                : [];
            if (saveFailures.length) {
                onNotify?.("Couldn't save this turn's state to disk.", 'error');
            }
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
                if (data.config && typeof data.config === 'object') setWorldConfig?.(data.config);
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
                const cmdHead = cur.slice(1).trim().split(/\s+/)[0]?.toLowerCase() || '';
                const silentStyleFeedback = cmdHead === 'good' || cmdHead === 'bad';
                const cmdMsg = (data.panels || [])
                    .map((p) => (p && typeof p.text === 'string' ? p.text.trim() : ''))
                    .filter(Boolean)
                    .join(' ');
                if (cmdMsg && !silentStyleFeedback) onNotify?.(cmdMsg, 'info');
            } else {
                replaceOrAppendTurn(normalizedTurn);
            }
            if (!isCommand && typeof window !== 'undefined') {
                window.dispatchEvent(new CustomEvent('et-st-narration-done'));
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
                    // Completion already showed these. The poll skips the same records.
                    persistFailuresAnnounced: saveFailures,
                });
            }
            const analystDeferred = isDeferredAnalystDiagnostics(data.diagnostics);
            setAnalystPending(analystDeferred);
            if (Array.isArray(data.characters)) {
                setCharacters(data.characters);
            }
            if (data.config && typeof data.config === 'object') setWorldConfig?.(data.config);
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

        const requestId = (crypto.randomUUID?.() ?? `turn-${Date.now()}-${Math.random()}`);
        // Set only after sync_complete/error (or a JSON body) has been applied once.
        let streamTerminal = false;

        const clearInFlightStreamBody = () => {
            if (streamTerminal) return;
            setTurns((prev) => {
                if (streamTurnIndex === null || streamTurnIndex >= prev.length) return prev;
                const row = prev[streamTurnIndex];
                if (!row?._pending) return prev;
                const out = [...prev];
                out[streamTurnIndex] = {
                    ...row,
                    panels: [],
                    narration_text: '',
                };
                return out;
            });
        };

        const runTurnRequest = async (useStream) => {
            streamTerminal = false;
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
                streamTerminal = true;
                return;
            }
            const delivered = await consumeTurnNdjsonStream(res.body.getReader(), {
                extractStreamingNarration,
                onStreamText: (text) => {
                    if (streamTerminal) return;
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
                    if (streamTerminal) return;
                    setTurns((prev) => {
                        if (streamTurnIndex === null || streamTurnIndex >= prev.length) return prev;
                        const out = [...prev];
                        out[streamTurnIndex] = applyStreamPhaseToTurn(out[streamTurnIndex], evt);
                        return out;
                    });
                },
                onStreamClear: () => {
                    if (streamTerminal) return;
                    setTurns((prev) => {
                        if (streamTurnIndex === null || streamTurnIndex >= prev.length) return prev;
                        const prevTurn = prev[streamTurnIndex];
                        // sync_complete already replaced this row. Those panels are final.
                        if (!prevTurn?._pending) return prev;
                        const out = [...prev];
                        out[streamTurnIndex] = {
                            ...prevTurn,
                            _pending: true,
                            _isStreaming: true,
                            _streamPhase: 'retry',
                            _streamStatus: 'Rewriting narration…',
                            panels: [],
                            narration_text: '',
                        };
                        return out;
                    });
                },
                onStatus: (evt) => {
                    if (streamTerminal) return;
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
                    if (streamTerminal) return;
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
                onComplete: (evt) => {
                    if (streamTerminal) return;
                    streamTerminal = true;
                    try {
                        applyCompletedTurn(evt);
                    } catch (applyErr) {
                        streamTerminal = false;
                        throw applyErr;
                    }
                },
            });
            if (!delivered && !streamTerminal) {
                if (turnReq.signal?.aborted) {
                    const reason = turnReq.signal.reason;
                    if (reason) throw reason;
                    throw new DOMException('The operation was aborted.', 'AbortError');
                }
                const failure = new Error('Turn stream ended without a result');
                failure.streamIncomplete = true;
                throw failure;
            }
        };

        const wantStream = getStreamNarrationEnabled();
        try {
            if (wantStream) {
                try {
                    await runTurnRequest(true);
                } catch (streamErr) {
                    // Terminal event already applied. Do not retry or replace that turn.
                    if (streamTerminal) return;
                    if (streamErr?.busy || isUserAbortError(streamErr) || streamErr?.streamIncomplete) {
                        throw streamErr;
                    }
                    clearInFlightStreamBody();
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
    }, [
        loading,
        sessionId,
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
        onNotify,
        setLoading,
    ]);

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

    return {
        submitTurn,
        continueScene,
        canContinueScene,
    };
}