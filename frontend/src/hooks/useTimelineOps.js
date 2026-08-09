import { useCallback } from 'react';
import { API_BASE } from '../utils/apiBase';
import { userInputFromTurnLog } from '../utils/turnEditing';
import { normalizeTurn } from '../utils/turnDrafts';

/**
 * Rewind / delete / branch timeline ops for the active play session.
 */
export function useTimelineOps({
    loading,
    setLoading,
    setInput,
    setCharacters,
    setScene,
    setTurnCount,
    setSessionId,
    setWorldState,
    setEventLog,
    setChronoState,
    setSessionPrefs,
    setGlobalInventory,
    setTurnLog,
    setTurns,
    setLastDiagnostics,
    setChatMode,
    setTargetCharacterId,
    refetchSessions,
} = {}) {
    const applyPlayPayload = useCallback((data, sid) => {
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
    }, [
        setCharacters,
        setScene,
        setTurnCount,
        setSessionId,
        setWorldState,
        setEventLog,
        setChronoState,
        setSessionPrefs,
        setGlobalInventory,
        setTurnLog,
        setTurns,
        setLastDiagnostics,
        setChatMode,
        setTargetCharacterId,
    ]);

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
        [loading, applyPlayPayload, refetchSessions, setInput, setLoading],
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
        [loading, applyPlayPayload, refetchSessions, setInput, setLoading],
    );

    const branchFromTurn = useCallback(
        async (turnNo, {
            setNavActiveView,
            setIsSetup,
            setSessionLabel,
            setWorldName,
            setUserChar,
            setUserCharLabel,
            setPersonaId,
            setWorldConfig,
            confirm,
            prompt,
        } = {}) => {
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
        [loading, applyPlayPayload, refetchSessions, setLoading, setTargetCharacterId],
    );

    return {
        applyPlayPayload,
        rewindToTurn,
        deleteTurn,
        branchFromTurn,
    };
}
