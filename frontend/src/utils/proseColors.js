/** Device-local colors for styled RP prose (dialogue / thought / action / emphasis). */

export const PROSE_COLOR_ROLES = ['dialogue', 'thought', 'action', 'emphasis'];

/**
 * Zinc-ladder defaults tuned to the app chrome (#E4E4E7 / #A1A1AA / #71717A):
 * speech a touch warmer and brighter, thought cooler and quieter,
 * action soft stone, emphasis near-white punch.
 */
export const DEFAULT_PROSE_COLORS = {
    dialogue: '#ebe8e2',
    thought: '#8b8b96',
    action: '#a9a69c',
    emphasis: '#f4f4f5',
    aside: '#c8c4bc',
};

const HEX_RE = /^#([0-9a-fA-F]{3}|[0-9a-fA-F]{6})$/;

/** Returns normalized #rrggbb or null if the string is not a complete hex color. */
export function parseProseColorHex(raw) {
    const s = String(raw || '').trim();
    if (!HEX_RE.test(s)) return null;
    if (s.length === 4) {
        const r = s[1];
        const g = s[2];
        const b = s[3];
        return `#${r}${r}${g}${g}${b}${b}`.toLowerCase();
    }
    return s.toLowerCase();
}

export function normalizeProseColor(raw, fallback) {
    return parseProseColorHex(raw)
        || String(fallback || DEFAULT_PROSE_COLORS.dialogue).toLowerCase();
}

export function normalizeProseColors(raw) {
    const src = raw && typeof raw === 'object' ? raw : {};
    const out = {};
    for (const role of PROSE_COLOR_ROLES) {
        out[role] = normalizeProseColor(src[role], DEFAULT_PROSE_COLORS[role]);
    }
    return out;
}

export function isDefaultProseColors(raw) {
    const table = normalizeProseColors(raw);
    return PROSE_COLOR_ROLES.every((role) => table[role] === DEFAULT_PROSE_COLORS[role]);
}

/** CSS custom properties applied to :root / play host. */
export function proseColorCssVars(colors) {
    const table = normalizeProseColors(colors);
    return {
        '--prose-dialogue': table.dialogue,
        '--prose-thought': table.thought,
        '--prose-action': table.action,
        '--prose-emphasis': table.emphasis,
        '--prose-aside': table.aside || DEFAULT_PROSE_COLORS.aside,
    };
}

export function applyProseColorVars(colors, root = typeof document !== 'undefined' ? document.documentElement : null) {
    if (!root?.style) return;
    const vars = proseColorCssVars(colors);
    // Untouched colors belong to the theme.
    const own = !isDefaultProseColors(colors);
    for (const [key, value] of Object.entries(vars)) {
        if (own) root.style.setProperty(key, value);
        else root.style.removeProperty(key);
    }
}
