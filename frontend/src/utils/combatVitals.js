/** When to surface HP/energy meters in play chrome. */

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
