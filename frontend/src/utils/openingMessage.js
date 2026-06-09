/** Strip one outer quote pair when the whole string is wrapped (not inline dialogue). */
export function stripOuterWrappingQuotes(text) {
    const t = String(text ?? '').trim();
    if (t.length < 2) return t;

    const pairs = [
        ['"', '"'],
        ['\u201c', '\u201d'],
        ['\u2018', '\u2019'],
    ];
    for (const [lo, hi] of pairs) {
        if (t.startsWith(lo) && t.endsWith(hi)) return t.slice(lo.length, -hi.length);
    }
    if (t.startsWith("'") && t.endsWith("'") && (t.match(/'/g) || []).length === 2) {
        return t.slice(1, -1);
    }
    return t;
}

export function normalizeOpeningMessage(text) {
    return stripOuterWrappingQuotes(String(text ?? ''));
}
