/** Deferred-analyst HUD helpers. Live `pending_analyst` is the worker gate.
 *
 * Sync roster fields (HP/energy/cooldowns/inventory, global_inventory) arrive on the
 * turn/regen payload from Python math and must update the HUD immediately — do not
 * gate them on deferred analyst. Location/time may still show a pending mark until
 * the poll finishes; combat chrome reads per-draft diagnostics, which already flip.
 */

const DONE_STATUSES = new Set(['success', 'skipped', 'error', 'failed']);

export function isDeferredAnalystDiagnostics(diagnostics) {
    const ap = diagnostics?.analyst_pipeline;
    if (!ap || typeof ap !== 'object') return false;
    const status = String(ap.status || '').trim().toLowerCase();
    if (DONE_STATUSES.has(status)) return false;
    return Boolean(ap.deferred || ap.reason === 'queued_background');
}

/** Max time to show the deferred-analyst spinner before giving up (ms). */
export const ANALYST_POLL_MAX_WALL_MS = 240_000;

/** Delay before poll attempt ``attempt`` (0 = first fetch). */
export function nextAnalystPollDelayMs(attempt) {
    const n = Math.max(0, Number(attempt) || 0);
    return Math.min(2000, Math.round(280 * (1.55 ** n)));
}

export function liveAnalystStillPending(data) {
    if (!data || typeof data !== 'object') return false;
    return data.pending_analyst === true;
}

/** Location HUD spinner — off while the scene pin is on. */
export function locationAnalystPending({ loading = false, analystPending = false, lockLocation = false } = {}) {
    return Boolean(loading || analystPending) && !lockLocation;
}

/** Time HUD spinner — off while the chrono pin is on. */
export function timeAnalystPending({ loading = false, analystPending = false, lockTime = false } = {}) {
    return Boolean(loading || analystPending) && !lockTime;
}

/** Input-strip “Updating world state” — off when both time and scene are pinned. */
export function globalAnalystPendingStrip({
    analystPending = false,
    loading = false,
    lockTime = false,
    lockLocation = false,
} = {}) {
    if (loading || !analystPending) return false;
    if (lockTime && lockLocation) return false;
    return true;
}
