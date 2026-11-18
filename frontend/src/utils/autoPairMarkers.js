import { normalizeProseMarkers, PROSE_MARKER_ROLES, wrapPair } from './proseMarkers';

/** Structural pairs always available in the play composer. */
const STRUCTURAL_PAIRS = [
    { open: '(', close: ')' },
    { open: '[', close: ']' },
    { open: '{', close: '}' },
    { open: '`', close: '`' },
];

const ASCII_QUOTE_ALIASES = {
    '"': ['"', '\u201c', '\u201d', '\u201e', '\u00ab', '\u00bb'],
    "'": ["'", '\u2018', '\u2019', '\u201a', '\u2039', '\u203a'],
};

function isWordChar(ch) {
    return /[A-Za-z0-9_]/.test(ch || '');
}

/**
 * Build opener → { open, close } from prose markers + structural pairs.
 * ASCII " / ' also map to configured dialogue / thought wrappers when those use quote glyphs.
 */
export function buildAutoPairTable(markers) {
    const table = new Map();
    const add = (open, close) => {
        if (!open || !close || open.length !== 1) return;
        if (!table.has(open)) table.set(open, { open, close });
    };

    const normalized = normalizeProseMarkers(markers);
    for (const role of PROSE_MARKER_ROLES) {
        const { open, close } = wrapPair(normalized[role] || '');
        add(open, close || open);
    }

    for (const pair of STRUCTURAL_PAIRS) {
        add(pair.open, pair.close);
    }

    for (const [ascii, glyphs] of Object.entries(ASCII_QUOTE_ALIASES)) {
        if (table.has(ascii)) continue;
        for (const role of PROSE_MARKER_ROLES) {
            const { open, close } = wrapPair(normalized[role] || '');
            if (open && glyphs.includes(open)) {
                table.set(ascii, { open, close: close || open });
                break;
            }
        }
    }

    return table;
}

function closerForKey(table, key) {
    for (const pair of table.values()) {
        if (pair.close === key) return pair.close;
    }
    return null;
}

/**
 * Decide auto-pair / wrap / skip-over / empty-pair backspace for a keydown.
 * Returns null when the browser should handle the key normally.
 */
export function resolveAutoPairAction({
    key,
    value,
    selectionStart,
    selectionEnd,
    markers = null,
}) {
    const text = String(value ?? '');
    const start = Math.max(0, Number(selectionStart) || 0);
    const end = Math.max(start, Number(selectionEnd) || 0);
    const table = buildAutoPairTable(markers);

    if (key === 'Backspace' && start === end && start > 0) {
        const before = text[start - 1];
        const after = text[start];
        const pair = before ? table.get(before) : null;
        if (pair && after === pair.close) {
            return {
                value: text.slice(0, start - 1) + text.slice(start + 1),
                selectionStart: start - 1,
                selectionEnd: start - 1,
            };
        }
        return null;
    }

    if (!key || key.length !== 1) return null;

    const pair = table.get(key);

    // Typing a closer when already before that closer → move past it.
    // For ASCII " mapped to curly dialogue, compare against the pair's close glyph.
    if (start === end && text[start]) {
        if (pair && text[start] === pair.close) {
            return {
                value: text,
                selectionStart: start + 1,
                selectionEnd: start + 1,
            };
        }
        if (!pair && closerForKey(table, key) === key && text[start] === key) {
            return {
                value: text,
                selectionStart: start + 1,
                selectionEnd: start + 1,
            };
        }
    }

    if (!pair) return null;

    // Don't auto-pair apostrophe mid-word (it's / isn't).
    if (key === "'" && start === end && isWordChar(text[start - 1])) {
        return null;
    }

    if (start !== end) {
        const selected = text.slice(start, end);
        return {
            value: text.slice(0, start) + pair.open + selected + pair.close + text.slice(end),
            selectionStart: start + pair.open.length,
            selectionEnd: start + pair.open.length + selected.length,
        };
    }

    return {
        value: text.slice(0, start) + pair.open + pair.close + text.slice(end),
        selectionStart: start + pair.open.length,
        selectionEnd: start + pair.open.length,
    };
}

/**
 * Apply auto-pair on a keydown for a controlled text field.
 * Returns true when the event was handled.
 */
export function applyAutoPairKeyDown(e, { markers, setValue }) {
    if (!e || e.defaultPrevented || e.isComposing) return false;
    if (e.ctrlKey || e.metaKey || e.altKey) return false;
    const el = e.target;
    if (!el || (el.tagName !== 'TEXTAREA' && el.tagName !== 'INPUT')) return false;
    if (typeof setValue !== 'function') return false;

    const action = resolveAutoPairAction({
        key: e.key,
        value: el.value,
        selectionStart: el.selectionStart,
        selectionEnd: el.selectionEnd,
        markers,
    });
    if (!action) return false;

    e.preventDefault();
    setValue(action.value);
    const selStart = action.selectionStart;
    const selEnd = action.selectionEnd;
    requestAnimationFrame(() => {
        try {
            if (document.activeElement === el) {
                el.setSelectionRange(selStart, selEnd);
            }
        } catch {
            /* ignore */
        }
    });
    return true;
}
