import { useCallback } from 'react';
import { API_BASE } from '../utils/apiBase';
import { settleWithTimeout } from '../utils/bootSplash';

export function useSavedSessionsApi({
    sessionId,
    onNotify,
    setSavedSessions,
    setSessionsLoaded,
} = {}) {
    const refetchSessions = useCallback(async () => {
        try {
            const res = await fetch(`${API_BASE}/api/sessions`);
            if (!res.ok) {
                onNotify?.('Could not fetch saved sessions.', 'error');
                return;
            }
            const data = await res.json();
            setSavedSessions(data.sessions || []);
        } catch {
            onNotify?.('Could not fetch saved sessions.', 'error');
        }
    }, [onNotify, setSavedSessions]);

    const fetchSessionsOnMount = useCallback(async () => {
        try {
            const res = await settleWithTimeout(
                fetch(`${API_BASE}/api/sessions`, {
                    signal: AbortSignal.timeout(15000),
                }),
                15000,
                'sessions timeout',
            );
            const data = await res.json();
            setSavedSessions(data.sessions || []);
        } catch {
            onNotify?.('Could not fetch saved sessions.', 'error');
        } finally { setSessionsLoaded(true); }
    }, [onNotify, setSavedSessions, setSessionsLoaded]);

    const renameSession = useCallback(async (sid, label) => {
        const trimmed = String(label ?? '').trim();
        try {
            const res = await fetch(`${API_BASE}/api/sessions/${encodeURIComponent(sid)}`, {
                method: 'PATCH',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ label: trimmed }),
            });
            if (!res.ok) {
                onNotify?.("Couldn't rename that session.", 'error');
                return false;
            }
            await refetchSessions();
            return true;
        } catch {
            onNotify?.("Couldn't rename that session.", 'error');
            return false;
        }
    }, [onNotify, refetchSessions]);

    const deleteSession = useCallback(async (sid) => {
        const id = String(sid || '').trim();
        if (!id) {
            onNotify?.('Could not delete session.', 'error');
            return false;
        }
        try {
            const res = await fetch(`${API_BASE}/api/sessions/${encodeURIComponent(id)}`, {
                method: 'DELETE',
            });
            if (!res.ok) {
                onNotify?.('Could not delete session.', 'error');
                return false;
            }
            setSavedSessions((prev) => prev.filter((s) => s.session_id !== id));
            if (id === sessionId) {
                localStorage.removeItem('ELEPHANTTAVERN_SESSION_ID');
            }
            return true;
        } catch {
            onNotify?.('Could not delete session.', 'error');
            return false;
        }
    }, [onNotify, sessionId, setSavedSessions]);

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
                const result = await res.json().catch(() => ({}));
                if (!res.ok || !result.session_id) {
                    const detail = result?.detail || result?.error;
                    const text = typeof detail === 'string' && detail.trim()
                        ? detail.trim()
                        : 'Import failed.';
                    onNotify?.(text, 'error');
                    return;
                }
                const listRes = await fetch(`${API_BASE}/api/sessions`);
                const listData = await listRes.json();
                setSavedSessions(listData.sessions || []);
                loadSessionFn?.(result.session_id);
            } catch (err) {
                const msg = String(err?.message || '').trim();
                onNotify?.(msg || 'Import failed.', 'error');
            }
        };
        fileInput.click();
    }, [onNotify, setSavedSessions]);

    return {
        refetchSessions,
        fetchSessionsOnMount,
        renameSession,
        deleteSession,
        exportSession,
        importSession,
    };
}
