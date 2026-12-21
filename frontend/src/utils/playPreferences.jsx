import {
    DEFAULT_PROSE_COLORS,
    applyProseColorVars,
    normalizeProseColors,
} from './proseColors';

export { DEFAULT_PROSE_COLORS, normalizeProseColors } from './proseColors';

const LS_FONT_MODE = 'ET_FONT_MODE';
const LS_CUSTOM_FONT = 'ET_CUSTOM_FONT';
const LS_PROSE_SIZE = 'ET_PROSE_SIZE';
const LS_PROSE_COLORS = 'ET_PROSE_COLORS';
const LS_SMART_BGM = 'ET_SMART_BGM';
const LS_SMART_BGM_AUTOPLAY = 'ET_SMART_BGM_AUTOPLAY';
const LS_CHRONO_CLOCK_FORMAT = 'ET_CHRONO_CLOCK_FORMAT';

const CUSTOM_FONT_STYLE_ID = 'et-custom-font-face';

export const FONT_MODES = [
    { label: 'Neutral (UI / readable)', value: 'neutral' },
    { label: 'Themed (Arimo)', value: 'themed' },
    { label: 'Custom import', value: 'custom' },
];

export const PROSE_SIZES = [
    { label: 'Compact', value: 'compact' },
    { label: 'Comfortable', value: 'comfortable' },
    { label: 'Spacious', value: 'spacious' },
];

function readJson(key, fallback = null) {
    try {
        const raw = localStorage.getItem(key);
        if (!raw) return fallback;
        return JSON.parse(raw);
    } catch {
        return fallback;
    }
}

export function loadFontMode() {
    try {
        const v = localStorage.getItem(LS_FONT_MODE);
        if (v === 'readable') return 'neutral';
        if (v === 'custom' && !loadCustomFont()) return 'neutral';
        if (v === 'jjk') {
            persistFontMode('themed');
            return 'themed';
        }
        if (v === 'themed') return 'themed';
        if (v && ['neutral', 'custom'].includes(v)) return v;
    } catch {
        /* ignore */
    }
    return 'neutral';
}

export function persistFontMode(mode) {
    try {
        localStorage.setItem(LS_FONT_MODE, String(mode || 'neutral'));
    } catch {
        /* ignore */
    }
}

export function loadCustomFont() {
    const data = readJson(LS_CUSTOM_FONT, null);
    if (!data || typeof data !== 'object') return null;
    const name = String(data.name || '').trim();
    const dataUrl = String(data.dataUrl || '').trim();
    const format = String(data.format || 'woff2').trim().toLowerCase();
    if (!name || !dataUrl.startsWith('data:')) return null;
    return { name, dataUrl, format };
}

export function persistCustomFont(font) {
    try {
        if (!font) {
            localStorage.removeItem(LS_CUSTOM_FONT);
            return;
        }
        localStorage.setItem(LS_CUSTOM_FONT, JSON.stringify(font));
    } catch {
        /* ignore */
    }
}

export function loadProseSize() {
    try {
        const v = localStorage.getItem(LS_PROSE_SIZE);
        if (v && PROSE_SIZES.some((x) => x.value === v)) return v;
    } catch {
        /* ignore */
    }
    return 'comfortable';
}

export function persistProseSize(size) {
    try {
        localStorage.setItem(LS_PROSE_SIZE, String(size || 'comfortable'));
    } catch {
        /* ignore */
    }
}

export function loadProseColors() {
    const raw = readJson(LS_PROSE_COLORS, null);
    // Migrate the previous pastel defaults so devices pick up the zinc ladder.
    if (raw && typeof raw === 'object') {
        const prev = {
            dialogue: '#e8b4a8',
            thought: '#b5a8d4',
            action: '#c9b896',
            emphasis: '#e8c89a',
        };
        const looksPrev = ['dialogue', 'thought', 'action', 'emphasis'].every(
            (k) => String(raw[k] || '').toLowerCase() === prev[k],
        );
        if (looksPrev) {
            try {
                localStorage.removeItem(LS_PROSE_COLORS);
            } catch {
                /* ignore */
            }
            return { ...DEFAULT_PROSE_COLORS };
        }
    }
    return normalizeProseColors(raw);
}

export function persistProseColors(colors) {
    try {
        const normalized = normalizeProseColors(colors);
        localStorage.setItem(LS_PROSE_COLORS, JSON.stringify(normalized));
        return normalized;
    } catch {
        return normalizeProseColors(colors);
    }
}

export function loadSmartBgm() {
    try {
        const v = localStorage.getItem(LS_SMART_BGM);
        if (v === '0') return false;
        if (v === '1') return true;
    } catch {
        /* ignore */
    }
    return true;
}

export function persistSmartBgm(enabled) {
    try {
        localStorage.setItem(LS_SMART_BGM, enabled ? '1' : '0');
    } catch {
        /* ignore */
    }
}

export function loadSmartBgmAutoplay() {
    try {
        const v = localStorage.getItem(LS_SMART_BGM_AUTOPLAY);
        if (v === '0') return false;
        if (v === '1') return true;
    } catch {
        /* ignore */
    }
    return true;
}

export function persistSmartBgmAutoplay(enabled) {
    try {
        localStorage.setItem(LS_SMART_BGM_AUTOPLAY, enabled ? '1' : '0');
    } catch {
        /* ignore */
    }
}

export function loadChronoClockFormat() {
    try {
        const v = localStorage.getItem(LS_CHRONO_CLOCK_FORMAT);
        if (v === '24') return '24';
    } catch {
        /* ignore */
    }
    return '12';
}

export function persistChronoClockFormat(format) {
    try {
        localStorage.setItem(LS_CHRONO_CLOCK_FORMAT, format === '24' ? '24' : '12');
    } catch {
        /* ignore */
    }
}

function injectCustomFontFace(font) {
    let el = document.getElementById(CUSTOM_FONT_STYLE_ID);
    if (!font) {
        el?.remove();
        document.documentElement.style.removeProperty('--font-custom');
        return;
    }
    if (!el) {
        el = document.createElement('style');
        el.id = CUSTOM_FONT_STYLE_ID;
        document.head.appendChild(el);
    }
    const family = font.name.replace(/["\\]/g, '');
    el.textContent = `@font-face{font-family:"${family}";src:url("${font.dataUrl}") format("${font.format}");font-display:swap;}`;
    document.documentElement.style.setProperty('--font-custom', `"${family}", var(--font-rp)`);
}

export function applyPlayPreferences({ fontMode, customFont, proseSize, proseColors } = {}) {
    const mode = fontMode || loadFontMode();
    const prose = proseSize || loadProseSize();
    const custom = customFont === undefined ? loadCustomFont() : customFont;
    const colors = proseColors === undefined ? loadProseColors() : normalizeProseColors(proseColors);

    document.body.setAttribute('data-font-mode', mode === 'jjk' ? 'themed' : mode);
    document.body.setAttribute('data-prose-size', prose);
    applyProseColorVars(colors);

    if (mode === 'custom' && custom) {
        injectCustomFontFace(custom);
    } else {
        injectCustomFontFace(null);
    }
}

export async function importFontFile(file) {
    if (!file) throw new Error('No file selected');
    const name = String(file.name || 'CustomFont').replace(/\.[^.]+$/, '').trim() || 'CustomFont';
    const ext = String(file.name || '').split('.').pop()?.toLowerCase() || '';
    const formatMap = { woff2: 'woff2', woff: 'woff', ttf: 'truetype', otf: 'opentype' };
    const format = formatMap[ext];
    if (!format) throw new Error('Use .woff2, .woff, .ttf, or .otf');

    const maxBytes = 4 * 1024 * 1024;
    if (file.size > maxBytes) throw new Error('Font file must be under 4 MB');

    const dataUrl = await new Promise((resolve, reject) => {
        const reader = new FileReader();
        reader.onload = () => resolve(String(reader.result || ''));
        reader.onerror = () => reject(new Error('Could not read font file'));
        reader.readAsDataURL(file);
    });

    const font = { name, dataUrl, format };
    persistCustomFont(font);
    return font;
}

export function clearCustomFont() {
    persistCustomFont(null);
}

const MUSIC_MOOD_TAGS = new Set(['combat', 'social', 'downtime']);

export function scoreMusicMood(mood, tags) {
    const m = String(mood || '').toLowerCase();
    if (!m || !MUSIC_MOOD_TAGS.has(m) || !Array.isArray(tags) || tags.length === 0) return 0;
    let best = 0;
    for (const tag of tags) {
        const t = String(tag || '').trim().toLowerCase();
        if (!t || !MUSIC_MOOD_TAGS.has(t)) continue;
        if (m.includes(t)) {
            best = Math.max(best, t.length + 2);
            continue;
        }
        if (t.includes(m)) {
            best = Math.max(best, m.length + 1);
            continue;
        }
        const moodWords = m.split(/[\s,_-]+/).filter(Boolean);
        const tagWords = t.split(/[\s,_-]+/).filter(Boolean);
        for (const mw of moodWords) {
            for (const tw of tagWords) {
                if (mw.length < 3 || tw.length < 3) continue;
                if (mw === tw || mw.includes(tw) || tw.includes(mw)) {
                    best = Math.max(best, Math.min(mw.length, tw.length) + 1);
                }
            }
        }
    }
    return best;
}
