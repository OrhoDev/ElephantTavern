/** Classify how the player typed their line (for edit chrome / legacy paths). */

export function hasQuotedSpeech(text) {
    return /["\u201c\u00ab][^"\u201d\u00bb]+["\u201d\u00bb]/.test(String(text || ''));
}

export function isFullyWrappedQuote(text) {
    const t = String(text || '').trim();
    if (t.length < 2) return false;
    const straight = t.startsWith('"') && t.endsWith('"');
    const curly = t.startsWith('\u201c') && t.endsWith('\u201d');
    if (!straight && !curly) return false;
    const inner = t.slice(1, -1);
    return !/\S/.test(inner.replace(/["\u201c\u201d]/g, '')) || !hasQuotedSpeech(inner);
}

export function classifyUserPlayInput(raw) {
    const t = String(raw || '').trim();
    if (!t) return 'narration';
    if (t.startsWith('//')) return 'narration';
    if (t.startsWith('**') && t.endsWith('**') && t.length >= 4) return 'action';
    if (t.startsWith('*') && t.endsWith('*') && t.length >= 2 && !t.startsWith('**')) return 'action';
    const thoughtWrapped =
        (t.startsWith("'") && t.endsWith("'"))
        || (t.startsWith('\u2018') && t.endsWith('\u2019'));
    if (thoughtWrapped && t.length >= 2 && !hasQuotedSpeech(t)) return 'thought';
    if (hasQuotedSpeech(t) && !isFullyWrappedQuote(t)) return 'mixed';
    if (isFullyWrappedQuote(t)) return 'speaking';
    if ((t.startsWith('"') && t.endsWith('"') && t.length >= 2) || (t.startsWith('\u201c') && t.endsWith('\u201d'))) {
        return 'speaking';
    }
    return 'narration';
}

/** @deprecated use narration / mixed */
export function classifyUserPlayInputLegacy(raw) {
    const kind = classifyUserPlayInput(raw);
    if (kind === 'mixed') return 'description';
    if (kind === 'narration') return 'description';
    return kind;
}
