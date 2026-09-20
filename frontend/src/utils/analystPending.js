/** Deferred-analyst HUD helpers. Live `pending_analyst` is the worker gate. */

const DONE_STATUSES = new Set(['success', 'skipped', 'error', 'failed']);

export function isDeferredAnalystDiagnostics(diagnostics) {
    const ap = diagnostics?.analyst_pipeline;
    if (!ap || typeof ap !== 'object') return false;
    const status = String(ap.status || '').trim().toLowerCase();
    if (DONE_STATUSES.has(status)) return false;
    return Boolean(ap.deferred || ap.reason === 'queued_background');
}

/** Delay before poll attempt ``attempt`` (0 = first fetch). */
export function nextAnalystPollDelayMs(attempt) {
    const n = Math.max(0, Number(attempt) || 0);
    return Math.min(2000, Math.round(280 * (1.55 ** n)));
}

export function liveAnalystStillPending(data) {
    if (!data || typeof data !== 'object') return false;
    return data.pending_analyst === true;
}
