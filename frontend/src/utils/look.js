/** How the app looks on this device: theme, story column, spacing, accent, own CSS. */

export const LOOK_KEY = 'ET_LOOK';
const STYLE_ID = 'et-own-css';
const MAX_CSS = 60_000;

export const THEMES = [
    { label: 'Dark', value: 'dark' },
    { label: 'Light', value: 'light' },
    { label: 'Same as this device', value: 'system' },
];

export const STORY_WIDTHS = [
    { label: 'Narrow', value: 'narrow' },
    { label: 'Book', value: 'book' },
    { label: 'Wide', value: 'wide' },
    { label: 'Whole window', value: 'full' },
];

export const LINE_SPACINGS = [
    { label: 'Tight', value: 'tight' },
    { label: 'Normal', value: 'normal' },
    { label: 'Airy', value: 'airy' },
];

const WIDTH_CSS = { narrow: '46rem', book: '58rem', wide: '76rem', full: '100%' };
const LINE_CSS = { tight: '1.4', airy: '1.85' };

export const DEFAULT_LOOK = { theme: 'dark', width: 'book', lines: 'normal', accent: '', css: '' };

const pick = (value, options, fallback) => (options.some((o) => o.value === value) ? value : fallback);

export function normalizeLook(raw) {
    const src = raw && typeof raw === 'object' ? raw : {};
    const accent = String(src.accent || '').trim().toLowerCase();
    return {
        theme: pick(src.theme, THEMES, DEFAULT_LOOK.theme),
        width: pick(src.width, STORY_WIDTHS, DEFAULT_LOOK.width),
        lines: pick(src.lines, LINE_SPACINGS, DEFAULT_LOOK.lines),
        accent: /^#[0-9a-f]{6}$/.test(accent) ? accent : '',
        css: typeof src.css === 'string' ? src.css.slice(0, MAX_CSS) : '',
    };
}

export function loadLook() {
    try {
        return normalizeLook(JSON.parse(localStorage.getItem(LOOK_KEY) || 'null'));
    } catch {
        return { ...DEFAULT_LOOK };
    }
}

export function persistLook(look) {
    const next = normalizeLook(look);
    try {
        localStorage.setItem(LOOK_KEY, JSON.stringify(next));
    } catch {
        /* private window */
    }
    return next;
}

const systemWantsLight = () => window.matchMedia?.('(prefers-color-scheme: light)')?.matches === true;

export function isLightLook(look) {
    return look.theme === 'light' || (look.theme === 'system' && systemWantsLight());
}

/** Black or white, whichever reads better on this colour. */
export function inkOn(hex) {
    const [r, g, b] = [1, 3, 5].map((i) => {
        const v = parseInt(hex.slice(i, i + 2), 16) / 255;
        return v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4;
    });
    const light = 0.2126 * r + 0.7152 * g + 0.0722 * b;
    return (light + 0.05) / 0.05 > 1.05 / (light + 0.05) ? '#141416' : '#ffffff';
}

/** Opening the app with ?plain leaves own CSS out, so a bad rule can always be undone. */
const ownCssIsOff = () => new URLSearchParams(window.location.search).has('plain');

export function applyLook(raw) {
    const look = normalizeLook(raw);
    const root = document.documentElement;
    root.setAttribute('data-theme', isLightLook(look) ? 'light' : 'dark');
    root.style.setProperty('--story-max', WIDTH_CSS[look.width]);
    const set = (name, value) => (value ? root.style.setProperty(name, value) : root.style.removeProperty(name));
    set('--prose-line-height-own', LINE_CSS[look.lines]);
    set('--accent', look.accent);
    set('--accent-text', look.accent && inkOn(look.accent));

    let tag = document.getElementById(STYLE_ID);
    const css = ownCssIsOff() ? '' : look.css;
    if (!css) {
        tag?.remove();
        return look;
    }
    if (!tag) {
        tag = document.createElement('style');
        tag.id = STYLE_ID;
    }
    tag.textContent = css;
    document.head.appendChild(tag); // last, so it wins
    return look;
}

/** Follow the device when it switches between day and night. */
export function watchSystemTheme(onChange) {
    const mq = window.matchMedia?.('(prefers-color-scheme: light)');
    mq?.addEventListener?.('change', onChange);
    return () => mq?.removeEventListener?.('change', onChange);
}
