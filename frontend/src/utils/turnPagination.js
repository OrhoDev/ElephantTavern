/** Pure helpers for client turn_log window + lazy prepend. */

export const EMPTY_TURN_PAGINATION = {
    total: 0,
    firstTurnNo: 0,
    hasOlder: false,
};

export function normalizeTurnPagination(raw) {
    if (!raw || typeof raw !== 'object') return { ...EMPTY_TURN_PAGINATION };
    const total = Number(raw.total);
    const firstTurnNo = Number(raw.first_turn_no ?? raw.firstTurnNo ?? 0);
    return {
        total: Number.isFinite(total) ? total : 0,
        firstTurnNo: Number.isFinite(firstTurnNo) ? firstTurnNo : 0,
        hasOlder: Boolean(raw.has_older ?? raw.hasOlder),
    };
}

export function turnEngineNo(entry) {
    if (!entry || typeof entry !== 'object') return 0;
    const t = entry.turn ?? entry.turn_count;
    const n = Number(t);
    return Number.isFinite(n) ? n : 0;
}

export function prependNormalizedTurns(existing, olderRows, normalizeTurn) {
    const prev = Array.isArray(existing) ? existing : [];
    const incoming = (olderRows || []).map((row) => normalizeTurn({ ...row, user_input: row.user_input }));
    if (!incoming.length) return prev;
    const seen = new Set(prev.map((t) => turnEngineNo(t)));
    const merged = [...incoming.filter((t) => !seen.has(turnEngineNo(t))), ...prev];
    merged.sort((a, b) => turnEngineNo(a) - turnEngineNo(b));
    return merged;
}

export function mergeSlicePagination(current, slicePagination) {
    const base = normalizeTurnPagination(current);
    const slice = normalizeTurnPagination(slicePagination);
    if (!slice.firstTurnNo) return base;
    return {
        total: base.total || slice.total,
        firstTurnNo: slice.firstTurnNo,
        hasOlder: Boolean(slice.has_older ?? slice.hasOlder),
    };
}
