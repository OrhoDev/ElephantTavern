export const TURN_DRAFT_FIELDS = [
    'scene',
    'panels',
    'narration_text',
    'characters',
    'world_state',
    'music_mood',
    'api_status',
    'tokens',
    'turn_count',
    'event_log',
    'diagnostics',
    'state_proof',
    'chrono',
    'global_inventory',
    'scene_plan',
    'roll_line',
    'blocked',
    'reason',
    'rule',
    'message',
];

export function withActiveDraftApplied(turn, activeIdx) {
    const next = { ...(turn || {}) };
    const drafts = Array.isArray(next.drafts) ? next.drafts : [];
    if (drafts.length === 0) return next;
    const idx = Math.max(0, Math.min(drafts.length - 1, Number(activeIdx ?? next.active_draft_index ?? 0) || 0));
    next.active_draft_index = idx;
    const active = drafts[idx] || {};
    TURN_DRAFT_FIELDS.forEach((k) => {
        if (Object.prototype.hasOwnProperty.call(active, k)) {
            next[k] = active[k];
        } else if (k === 'diagnostics' || k === 'state_proof') {
            // Drop the previous take's receipt when this draft has none of its own.
            delete next[k];
        }
    });
    return next;
}

export function normalizeTurn(turn) {
    if (!turn || typeof turn !== 'object') return turn;
    const next = { ...turn };
    if (!Array.isArray(next.drafts) || next.drafts.length === 0) {
        const hasBody = Array.isArray(next.panels) || typeof next.narration_text === 'string';
        if (!hasBody || next.isError) return next;
        const draft0 = {};
        TURN_DRAFT_FIELDS.forEach((k) => {
            if (Object.prototype.hasOwnProperty.call(next, k)) draft0[k] = next[k];
        });
        next.drafts = [draft0];
        next.active_draft_index = 0;
    }
    return withActiveDraftApplied(next, next.active_draft_index);
}

export function readActiveDraft(turn) {
    if (!turn || !Array.isArray(turn.drafts) || turn.drafts.length === 0) return null;
    const raw = Number(turn.active_draft_index ?? 0);
    const idx = Number.isFinite(raw) ? Math.max(0, Math.min(turn.drafts.length - 1, raw)) : 0;
    return { draft: turn.drafts[idx] || null, idx };
}

/** Right-arrow on the last stored take generates another. Earlier takes only cycle. */
export function nextDraftAction(activeIdx, draftCount) {
    const total = Number(draftCount) || 0;
    if (total <= 0) return 'none';
    const current = Number(activeIdx);
    const idx = Number.isFinite(current) ? current : 0;
    if (idx >= total - 1) return 'generate';
    return 'select';
}
