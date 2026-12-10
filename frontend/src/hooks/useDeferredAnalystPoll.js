import { useState, useCallback, useRef, useEffect } from 'react';
import { API_BASE } from '../utils/apiBase';
import { buildPlayTurnProof } from '../components/play/PlayTurnStatus';
import { slimStateProofFromDiagnostics } from '../components/play/turnProofCopy';
import { withActiveDraftApplied } from '../utils/turnDrafts';
import {
    ANALYST_POLL_MAX_WALL_MS,
    isDeferredAnalystDiagnostics,
    liveAnalystStillPending,
    nextAnalystPollDelayMs,
} from '../utils/analystPending';

function persistFailureIdentity(failure) {
    if (!failure || typeof failure !== 'object') return '';
    return [
        failure.stage,
        failure.turn,
        failure.error,
        failure.at,
        failure.memory_session_id,
    ].map((part) => String(part ?? '')).join('\0');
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

/**
 * Poll /api/session/live after a turn when analyst merge is deferred.
 */
export function useDeferredAnalystPoll({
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
} = {}) {
    const analystPollRef = useRef(null);
    const analystPollGenRef = useRef(0);
    const [analystPending, setAnalystPending] = useState(false);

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
            if (data.config && typeof data.config === 'object') setWorldConfig?.(data.config);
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
                        memory_retrieval: td.memory_retrieval != null
                            ? td.memory_retrieval
                            : cur.diagnostics?.memory_retrieval,
                        recall: td.recall != null ? td.recall : cur.diagnostics?.recall,
                    };
                    const nextProof = slimStateProofFromDiagnostics(nextDiag);
                    let nextTurn = {
                        ...cur,
                        diagnostics: nextDiag,
                        ...(nextProof ? { state_proof: nextProof } : {}),
                    };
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
                                    ...(nextProof ? { state_proof: nextProof } : {}),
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
                                patchTurnByTurnNumberRef?.current?.(turnPayload);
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
                const announced = Array.isArray(meta.persistFailuresAnnounced)
                    ? new Set(meta.persistFailuresAnnounced.map(persistFailureIdentity))
                    : null;
                const saveFailures = (Array.isArray(data.persist_failures) ? data.persist_failures : [])
                    .filter((f) => !Number.isFinite(expectedTurn) || Number(f?.turn) === expectedTurn)
                    .filter((f) => !announced || !announced.has(persistFailureIdentity(f)));
                if (saveFailures.length && typeof onNotify === 'function') {
                    onNotify("Couldn't save this turn's state to disk.", 'error');
                }
                finishPending();
            } catch {
                if (stillMine()) schedule();
            }
        };

        schedule();
    }, [
        applyPlayProjections,
        bumpPlayRailHints,
        clearAnalystPoll,
        onNotify,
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
    ]);

    useEffect(() => () => clearAnalystPoll(), [clearAnalystPoll]);

    return {
        analystPending,
        setAnalystPending,
        clearAnalystPoll,
        pollSessionLiveAfterAnalyst,
    };
}