const INTERACTIVE_SELECTOR = 'button, a, input, textarea, select, summary, [role="button"]';

export const DRAFT_SWIPE_MIN_DISTANCE = 48;
export const DRAFT_SWIPE_AXIS_LOCK = 1.15;

export function swipeTargetIsInteractive(target) {
    if (!target || typeof target.closest !== 'function') return false;
    return Boolean(target.closest(INTERACTIVE_SELECTOR));
}

export function hasNonemptyTextSelection() {
    if (typeof window === 'undefined' || typeof window.getSelection !== 'function') return false;
    const sel = window.getSelection();
    return Boolean(sel && !sel.isCollapsed && String(sel.toString() || '').trim());
}

/**
 * Map a completed finger gesture onto draft prev/next.
 * Swipe left (negative dx) advances; swipe right goes back.
 */
export function resolveDraftSwipe({
    dx,
    dy,
    minDistance = DRAFT_SWIPE_MIN_DISTANCE,
    axisLock = DRAFT_SWIPE_AXIS_LOCK,
    canPrev = false,
    canNext = false,
    busy = false,
    fromInteractive = false,
    selectingText = false,
} = {}) {
    if (busy || fromInteractive || selectingText) return null;
    const x = Number(dx);
    const y = Number(dy);
    if (!Number.isFinite(x) || !Number.isFinite(y)) return null;
    if (Math.abs(x) < minDistance) return null;
    if (Math.abs(x) < Math.abs(y) * axisLock) return null;
    if (x < 0) return canNext ? 'next' : null;
    return canPrev ? 'prev' : null;
}
