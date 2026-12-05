/**
 * Two-letter monogram from a display name or id slug.
 * Multi-word / snake / kebab → first letter of the first two tokens (Jordan Reed → JR).
 * Single token → first two characters (Megumi → ME).
 */
export function initialsFromLabel(raw, fallback = '?') {
    const s = String(raw || '').trim();
    if (!s) return fallback;
    const words = s.split(/[\s_\-]+/).filter(Boolean);
    if (words.length >= 2) {
        const a = words[0][0] || '';
        const b = words[1][0] || '';
        const pair = `${a}${b}`.toUpperCase();
        return pair || fallback;
    }
    return s.substring(0, Math.min(2, s.length)).toUpperCase() || fallback;
}
