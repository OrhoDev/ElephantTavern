/** App-wide RP wrappers. Mirrors engine/user_input_segments.py */

export const PROSE_MARKER_ROLES = ['narration', 'action', 'dialogue', 'thought'];

export const DEFAULT_PROSE_MARKERS = {
    narration: '',
    action: '*',
    dialogue: '"',
    thought: "'",
};

const MAX_WRAPPER_LEN = 12;

export function wrapPair(raw) {
    let s = String(raw || '')
        .replace(/[\r\n<>]/g, '')
        .trim();
    if (s.length > MAX_WRAPPER_LEN) s = s.slice(0, MAX_WRAPPER_LEN);
    if (!s) return { open: '', close: '' };
    if (s.includes('...')) {
        const idx = s.indexOf('...');
        const open = s.slice(0, idx).trim().slice(0, MAX_WRAPPER_LEN);
        const close = s.slice(idx + 3).trim().slice(0, MAX_WRAPPER_LEN);
        return { open, close };
    }
    const reversed = [...s].reverse().join('');
    return { open: s, close: s === reversed ? s : reversed };
}

function canonicalWrapperField(open, close) {
    if (!open && !close) return '';
    if (open === close || (open && [...open].reverse().join('') === close)) return open;
    if (close) return `${open}...${close}`;
    return open;
}

export function normalizeProseMarkers(raw) {
    const src = raw && typeof raw === 'object' ? raw : {};
    const out = {};
    const seen = new Set();
    for (const role of PROSE_MARKER_ROLES) {
        const val = Object.prototype.hasOwnProperty.call(src, role)
            ? (src[role] == null ? '' : String(src[role]))
            : DEFAULT_PROSE_MARKERS[role];
        let { open, close } = wrapPair(val);
        const key = `${open}\0${close}`;
        if (open && seen.has(key)) {
            const fallback = wrapPair(DEFAULT_PROSE_MARKERS[role]);
            const fbKey = `${fallback.open}\0${fallback.close}`;
            if (fallback.open && !seen.has(fbKey)) {
                open = fallback.open;
                close = fallback.close;
            } else {
                open = '';
                close = '';
            }
        }
        if (open) seen.add(`${open}\0${close}`);
        out[role] = canonicalWrapperField(open, close);
    }
    return out;
}

export function isDefaultProseMarkers(raw) {
    const table = normalizeProseMarkers(raw);
    return PROSE_MARKER_ROLES.every((role) => table[role] === DEFAULT_PROSE_MARKERS[role]);
}

export function unmarkedProseRole(markers) {
    const table = normalizeProseMarkers(markers);
    for (const role of PROSE_MARKER_ROLES) {
        const { open } = wrapPair(table[role] || '');
        if (!open) return role;
    }
    return 'narration';
}

export function proseInputPlaceholder(markers) {
    const table = normalizeProseMarkers(markers);
    const bits = [];
    const { open: nOpen } = wrapPair(table.narration || '');
    bits.push(nOpen ? `${nOpen}narration${wrapPair(table.narration).close}` : 'Plain narration');
    const d = wrapPair(table.dialogue || '');
    bits.push(d.open ? `${d.open}speech${d.close}` : 'speech');
    const t = wrapPair(table.thought || '');
    bits.push(t.open ? `${t.open}thought${t.close}` : 'thought');
    const a = wrapPair(table.action || '');
    bits.push(a.open ? `${a.open}action${a.close}` : 'action');
    return bits.join(', ');
}
