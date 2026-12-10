/** When to surface / emphasize HP/energy meters in play chrome. */

/**
 * Diagnostics for the beat whose narration is on screen.
 * Each turn stores the selected take on `drafts[active_draft_index].diagnostics`
 * (copied onto the turn when that take is applied). A global last response can
 * still belong to a different take, so it is used only while the live latest
 * turn has no diagnostics yet.
 */
export function diagnosticsForCombatChrome(turns, lastDiagnostics, activeIndex = null) {
    const list = Array.isArray(turns) ? turns : [];
    const latestIdx = list.length - 1;
    if (latestIdx < 0) return null;

    let idx = latestIdx;
    if (Number.isInteger(activeIndex) && activeIndex >= 0 && activeIndex <= latestIdx) {
        idx = activeIndex;
    }

    const diag = activeTakeDiagnostics(list[idx]);
    if (diag) return diag;
    if (idx === latestIdx && lastDiagnostics && typeof lastDiagnostics === 'object') {
        return lastDiagnostics;
    }
    return null;
}

function activeTakeDiagnostics(turn) {
    if (!turn || typeof turn !== 'object') return null;
    const drafts = Array.isArray(turn.drafts) ? turn.drafts : null;
    if (drafts && drafts.length > 0) {
        const raw = Number(turn.active_draft_index ?? 0);
        const draftIdx = Number.isFinite(raw)
            ? Math.max(0, Math.min(drafts.length - 1, raw))
            : 0;
        const draft = drafts[draftIdx];
        if (!draft || typeof draft !== 'object') return null;
        if (!Object.prototype.hasOwnProperty.call(draft, 'diagnostics')) return null;
        const diag = draft.diagnostics;
        return diag && typeof diag === 'object' ? diag : null;
    }
    const diag = turn.diagnostics;
    return diag && typeof diag === 'object' ? diag : null;
}

/** True only when this beat's diagnostics say combat is on. */
export function combatActiveFromDiagnostics(diagnostics) {
    if (!diagnostics || typeof diagnostics !== 'object') return false;

    const dpr = diagnostics.dpr;
    if (dpr && typeof dpr === 'object' && typeof dpr.combat_active === 'boolean') {
        return dpr.combat_active;
    }

    const extractions = Array.isArray(diagnostics?.analyst_pipeline?.extractions)
        ? diagnostics.analyst_pipeline.extractions
        : [];
    for (let i = extractions.length - 1; i >= 0; i -= 1) {
        const ext = extractions[i];
        if (ext?.type === 'combat_state' && typeof ext.combat_active === 'boolean') {
            return Boolean(ext.combat_active);
        }
    }
    return false;
}

export function shouldShowCombatVitals(diagnostics) {
    if (!diagnostics || typeof diagnostics !== 'object') return false;

    const dpr = diagnostics.dpr;
    if (dpr && typeof dpr === 'object') {
        if (dpr.combat_active === true) return true;
        if (dpr.is_combat_move === true) return true;
        if (String(dpr.mode || '').toLowerCase() === 'combat') return true;
    }

    const extractions = Array.isArray(diagnostics?.analyst_pipeline?.extractions)
        ? diagnostics.analyst_pipeline.extractions
        : [];

    for (let i = extractions.length - 1; i >= 0; i -= 1) {
        const ext = extractions[i];
        if (ext?.type === 'combat_state' && typeof ext.combat_active === 'boolean') {
            return Boolean(ext.combat_active);
        }
    }

    // A vitals hit this turn is enough signal to keep meters visible.
    if (extractions.some((ext) => ext?.type === 'vitals_delta')) return true;

    return false;
}

/** True when this one resource is below its max. */
export function resourceIsDepleted(current, max) {
    const cur = Number(current);
    const mx = Number(max);
    if (!Number.isFinite(cur) || !Number.isFinite(mx) || mx <= 0) return false;
    return cur < mx;
}

/**
 * Dim a single meter when out of combat and that meter is topped off.
 * Other meters on the same card are evaluated independently.
 */
export function shouldDimResourceMeter({
    diagnostics = null,
    current,
    max,
    forceBright = false,
} = {}) {
    if (forceBright) return false;
    if (shouldShowCombatVitals(diagnostics)) return false;
    if (resourceIsDepleted(current, max)) return false;
    return true;
}
