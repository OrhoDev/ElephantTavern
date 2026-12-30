const PARTS = [
    ['system', 'Instructions and characters'],
    ['story', 'The last scenes, word for word'],
    ['memory', 'Memories brought back'],
    ['world', 'Place, people and world'],
    ['turn', 'Your message and this turn'],
];

/** How full the last story prompt was, or null when the turn did not send one. */
export function promptGauge(budget) {
    const cap = Number(budget?.cap_chars) || 0;
    const used = Number(budget?.final_chars) || 0;
    if (cap <= 0 || used <= 0) return null;
    const system = Number(budget.system_chars) || 0;
    const tokens = (Number(budget.estimated_tokens) || used / 4) + (Number(budget.system_estimated_tokens) || system / 4);
    const all = used + system;
    const chars = { system, ...(budget.shares || {}) };
    return {
        percent: Math.min(100, Math.round((100 * all) / (cap + system))),
        tokens: Math.round(tokens),
        room: Math.round((tokens * (cap + system)) / all),
        trimmed: Boolean(budget.truncated),
        parts: PARTS.filter(([key]) => chars[key] > 0).map(([key, label]) => ({
            key, label, tokens: Math.round((tokens * chars[key]) / all), percent: Math.round((100 * chars[key]) / all),
        })),
    };
}

export const shortCount = (n) => (n < 1000 ? String(n) : `${(n / 1000).toFixed(n < 10_000 ? 1 : 0)}k`);
