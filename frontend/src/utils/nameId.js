/**
 * Plain a-z0-9 ids for names in any alphabet. Same rule as engine/name_ids.py:
 * both sides must give one name one id.
 */

/** Eight hex digits when a plain id would lose letters of this name, else ''. */
export function fingerprint(name) {
    const text = String(name || '').trim().toLowerCase().normalize('NFC');
    const plain = text.normalize('NFKD').replace(/\p{M}/gu, '');
    const letters = plain.match(/[\p{L}\p{N}]/gu) || [];
    if (!text || (letters.length && letters.every((ch) => ch < '\x80'))) return '';
    let value = 0x811c9dc5; // FNV-1a, 32 bit
    for (const byte of new TextEncoder().encode(text)) {
        value = Math.imul(value ^ byte, 0x01000193) >>> 0;
    }
    return value.toString(16).padStart(8, '0');
}

/** `base` is the plain part, already in the caller's own style. `word` stands in for an empty one. */
export function withFingerprint(base, name, { word = '', limit = 64 } = {}) {
    const mark = fingerprint(name);
    if (!mark) return (base || word).slice(0, limit);
    const start = (String(base).replace(/^_+|_+$/g, '') || word).slice(0, limit - 9).replace(/_+$/, '');
    return start ? `${start}_${mark}` : mark;
}

export function nameId(name, { word = '', limit = 64 } = {}) {
    const base = String(name || '')
        .trim()
        .toLowerCase()
        .replace(/[^a-z0-9]+/g, '_')
        .replace(/^_+|_+$/g, '');
    return withFingerprint(base, name, { word, limit });
}

/** A world id drops other signs instead of putting `_` there: "Ash's Town" is ashs_town. '' without a name. */
export function worldId(name) {
    const base = String(name || '')
        .trim()
        .toLowerCase()
        .replace(/\s+/g, '_')
        .replace(/[^a-z0-9_]/g, '');
    return base || String(name || '').trim() ? withFingerprint(base, name, { word: 'world' }) : '';
}
