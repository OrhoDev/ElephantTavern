/**
 * Split player input into narration / action / thought / dialogue segments.
 *
 * Mirrors engine/user_input_segments.py. Default (simple) markers:
 * - plain text → narration
 * - "..." → dialogue
 * - *...* → non-dialogue (action / staging / inner beat)
 * - **...** → emphasized action
 * Set a thought wrapper in Settings to enable '...' and *"..."* as thought.
 */

import {
    DEFAULT_PROSE_MARKERS,
    isSimpleProseMarkers,
    normalizeProseMarkers,
    unmarkedProseRole,
    wrapPair,
} from './proseMarkers';

const USER_TOKEN_RE = new RegExp(
    String.raw`([\u0022\u201c\u00ab][^\u0022\u201d\u00bb]+[\u0022\u201d\u00bb]|\*[\u0022\u201c][^\u0022\u201d*]+[\u0022\u201d]\*|\*\*[^*]+\*\*|\*[^*]+\*)`,
    'gi',
);

const DIALOGUE_TOKEN_RE = /^[\u0022\u201c\u00ab][^\u0022\u201d\u00bb]+[\u0022\u201d\u00bb]$/;
const THOUGHT_TOKEN_RE = /^(?:'(?:[^']|'[a-zA-Z])*'|\u2018(?:[^\u2018\u2019]|'[a-zA-Z])*\u2019)$/;
const ASTERISK_THOUGHT_TOKEN_RE = /^\*[\u0022\u201c][^\u0022\u201d*]+[\u0022\u201d]\*$/;
const ACTION_TOKEN_RE = /^\*[^*]+\*$/;
const ACTION_EMPHASIS_TOKEN_RE = /^\*\*[^*]+\*\*$/;
const MARKUP_HINT_RE = /[\u0022\u201c\u00ab\*]/;

export function userBodyForPlay(raw, userName = '', markers) {
    let t = String(raw || '').trim();
    if (t.startsWith('//')) t = t.slice(2).trim();
    const name = String(userName || '').trim();
    if (name) {
        const escaped = name.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
        t = t.replace(new RegExp(`^${escaped}\\s*:\\s*`, 'i'), '').trim();
    }
    let starts = '*"\u201c';
    const table = markers != null ? normalizeProseMarkers(markers) : DEFAULT_PROSE_MARKERS;
    for (const role of Object.keys(table)) {
        const { open } = wrapPair(table[role] || '');
        if (open) starts += open[0];
    }
    const startClass = starts.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
    if (new RegExp(`^[^:]+:\\s*(?:[${startClass}]|\\*\\*)`).test(t)) {
        t = t.replace(/^[^:]+:\s*/, '').trim();
    }
    return t;
}

/** Strip outer ' or ' curly quotes from a thought span. */
export function stripUserThoughtQuotes(text) {
    let t = String(text || '').trim();
    if (t.startsWith('*') && t.endsWith('*') && t.length >= 4) {
        t = t.slice(1, -1).trim();
    }
    if (!/^['\u2018\u0022\u201c]/.test(t)) return t;
    const open = t[0];
    const close = open === '\u2018' ? '\u2019' : open === '\u201c' ? '\u201d' : open === '\u0022' ? '"' : "'";
    t = t.slice(1);
    t = t.replace(new RegExp(`${close}([.!?…,;:])$`), '$1');
    if (t.endsWith(close)) t = t.slice(0, -1);
    return t.trim();
}

/** @deprecated use stripUserThoughtQuotes */
export const stripUserActionQuotes = stripUserThoughtQuotes;

function stripAsteriskThought(text) {
    let t = String(text || '').trim();
    if (t.startsWith('*') && t.endsWith('*') && t.length >= 4) {
        t = t.slice(1, -1).trim();
    }
    if (t.length >= 2 && '"“'.includes(t[0]) && '"”'.includes(t[t.length - 1])) {
        return t.slice(1, -1).trim();
    }
    return stripUserThoughtQuotes(t);
}

function soleSegmentType(src) {
    const t = String(src || '').trim();
    if (DIALOGUE_TOKEN_RE.test(t)) return 'dialogue';
    if (ASTERISK_THOUGHT_TOKEN_RE.test(t)) return 'thought';
    if (THOUGHT_TOKEN_RE.test(t)) return 'thought';
    if (ACTION_EMPHASIS_TOKEN_RE.test(t)) return 'action_emphasis';
    if (ACTION_TOKEN_RE.test(t)) return 'action';
    return 'narration';
}

function segmentFromToken(tok, { simple = true } = {}) {
    const t = String(tok || '').trim();
    if (ACTION_EMPHASIS_TOKEN_RE.test(t)) {
        return { type: 'action_emphasis', text: t.slice(2, -2).trim() };
    }
    if (ASTERISK_THOUGHT_TOKEN_RE.test(t)) {
        const inner = stripAsteriskThought(t);
        if (simple) return { type: 'action', text: inner };
        return { type: 'thought', text: inner };
    }
    if (ACTION_TOKEN_RE.test(t)) {
        return { type: 'action', text: t.slice(1, -1).trim() };
    }
    if (DIALOGUE_TOKEN_RE.test(t)) {
        return { type: 'dialogue', text: t.slice(1, -1).trim() };
    }
    if (!simple && THOUGHT_TOKEN_RE.test(t)) {
        return { type: 'thought', text: stripUserThoughtQuotes(t) };
    }
    return null;
}

function buildDefaultUserTokenRe(table) {
    const parts = [
        '[\\u0022\\u201c\\u00ab][^\\u0022\\u201d\\u00bb]+[\\u0022\\u201d\\u00bb]',
        '\\*[\\u0022\\u201c][^\\u0022\\u201d*]+[\\u0022\\u201d]\\*',
        '\\*\\*[^*]+\\*\\*',
        '\\*[^*]+\\*',
    ];
    const { open: tOpen } = wrapPair(table.thought || '');
    if (tOpen === "'") {
        parts.splice(
            1,
            0,
            "(?:'(?:[^']|'[a-zA-Z])*'|\\u2018(?:[^\\u2018\\u2019]|'[a-zA-Z])*\\u2019)",
        );
    }
    return new RegExp(`(${parts.join('|')})`, 'gi');
}

function gapSegment(rawSlice, hasPrior, role = 'narration') {
    const raw = String(rawSlice || '');
    if (!raw.trim()) return null;
    const text = raw.trim();
    if (hasPrior && /^\s/.test(raw)) {
        return { type: role, text: ` ${text}` };
    }
    return { type: role, text };
}

function narrationFromGap(rawSlice, hasPrior) {
    return gapSegment(rawSlice, hasPrior, 'narration');
}

/** Insert a space between inline segments when glue would mash words together. */
export function needsSpaceBetweenSegments(prev, next) {
    if (!prev?.text || !next?.text) return false;
    if (/\s$/.test(prev.text)) return false;
    if (/^\s/.test(next.text)) return false;
    if (/^[,.;:!?)\]]/.test(next.text)) return false;
    return true;
}

function escapeRegExp(s) {
    return String(s || '').replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
}

function innerRegex(close) {
    if (close.length === 1) return `[^${escapeRegExp(close)}]+`;
    return `(?:(?!${escapeRegExp(close)}).)+?`;
}

function stripWrapper(text, open, close) {
    let t = String(text || '').trim();
    if (open && t.startsWith(open)) t = t.slice(open.length);
    if (close && t.endsWith(close)) t = t.slice(0, t.length - close.length);
    return t.trim();
}

function customTokenSpecs(markers) {
    const table = normalizeProseMarkers(markers);
    const specs = [];
    const action = wrapPair(table.action || '');
    const dialogue = wrapPair(table.dialogue || '');

    if (action.open === '*' && dialogue.open === '"' && wrapPair(table.thought || '').open) {
        specs.push({
            kind: 'thought',
            open: '*"',
            close: '"*',
            test: (t) => ASTERISK_THOUGHT_TOKEN_RE.test(t),
            strip: stripAsteriskThought,
        });
    }
    if (action.open === '*') {
        specs.push({
            kind: 'action_emphasis',
            open: '**',
            close: '**',
            test: (t) => ACTION_EMPHASIS_TOKEN_RE.test(t),
            strip: (tok) => tok.trim().slice(2, -2).trim(),
        });
    }

    for (const role of ['narration', 'action', 'dialogue', 'thought']) {
        const { open, close } = wrapPair(table[role] || '');
        if (!open) continue;
        if (role === 'dialogue' && open === '"') {
            specs.push({
                kind: 'dialogue',
                open,
                close,
                test: (t) => DIALOGUE_TOKEN_RE.test(t),
                strip: (tok) => tok.trim().slice(1, -1).trim(),
            });
            continue;
        }
        if (role === 'thought' && open === "'") {
            specs.push({
                kind: 'thought',
                open,
                close,
                test: (t) => THOUGHT_TOKEN_RE.test(t),
                strip: stripUserThoughtQuotes,
            });
            continue;
        }
        if (role === 'action' && open === '*') {
            specs.push({
                kind: 'action',
                open,
                close,
                test: (t) => ACTION_TOKEN_RE.test(t),
                strip: (tok) => tok.trim().slice(1, -1).trim(),
            });
            continue;
        }
        const compiled = new RegExp(`^${escapeRegExp(open)}${innerRegex(close)}${escapeRegExp(close)}$`);
        specs.push({
            kind: role,
            open,
            close,
            test: (t) => compiled.test(t),
            strip: (tok) => stripWrapper(tok, open, close),
        });
    }

    specs.sort((a, b) => (b.open.length + b.close.length) - (a.open.length + a.close.length));
    return specs;
}

function customFinditer(src, specs) {
    const combined = [];
    for (const spec of specs) {
        if (spec.kind === 'thought' && spec.open === "'") {
            combined.push("(?<=^|\\s)(?:'(?:[^']|'[a-zA-Z])*'|\\u2018(?:[^\\u2018\\u2019]|'[a-zA-Z])*\\u2019)");
            continue;
        }
        if (spec.kind === 'dialogue' && spec.open === '"') {
            combined.push('[\\u0022\\u201c\\u00ab][^\\u0022\\u201d\\u00bb]+[\\u0022\\u201d\\u00bb]');
            continue;
        }
        if (spec.kind === 'thought' && spec.open === '*"') {
            combined.push('\\*[\\u0022\\u201c][^\\u0022\\u201d*]+[\\u0022\\u201d]\\*');
            continue;
        }
        combined.push(`${escapeRegExp(spec.open)}${innerRegex(spec.close)}${escapeRegExp(spec.close)}`);
    }
    if (!combined.length) return [];
    const tokenRe = new RegExp(`(${combined.join('|')})`, 'g');
    const out = [];
    let m;
    while ((m = tokenRe.exec(src)) !== null) {
        out.push(m);
    }
    return out;
}

function segmentFromCustomToken(tok, specs) {
    const t = String(tok || '').trim();
    for (const spec of specs) {
        if (spec.test(t)) return { type: spec.kind, text: spec.strip(t) };
    }
    return null;
}

function parseCustomSegments(src, markers) {
    const specs = customTokenSpecs(markers);
    const gapRole = unmarkedProseRole(markers);
    const out = [];
    let cursor = 0;
    for (const m of customFinditer(src, specs)) {
        const beforeSeg = gapSegment(src.slice(cursor, m.index), out.length > 0, gapRole);
        if (beforeSeg) out.push(beforeSeg);
        const seg = segmentFromCustomToken(m[0], specs);
        if (seg) out.push(seg);
        cursor = m.index + m[0].length;
    }
    const afterSeg = gapSegment(src.slice(cursor), out.length > 0, gapRole);
    if (afterSeg) out.push(afterSeg);
    if (out.length) return out;
    const sole = segmentFromCustomToken(src, specs);
    if (sole) return [sole];
    return [{ type: gapRole, text: src }];
}

function parseDefaultSegments(src, table) {
    const tokenRe = buildDefaultUserTokenRe(table);
    const out = [];
    let cursor = 0;
    let m;
    tokenRe.lastIndex = 0;
    while ((m = tokenRe.exec(src)) !== null) {
        const beforeSeg = narrationFromGap(src.slice(cursor, m.index), out.length > 0);
        if (beforeSeg) out.push(beforeSeg);

        const seg = segmentFromToken(m[0], { simple: true });
        if (seg) out.push(seg);

        cursor = m.index + m[0].length;
    }
    const afterSeg = narrationFromGap(src.slice(cursor), out.length > 0);
    if (afterSeg) out.push(afterSeg);

    if (out.length) return out;

    const kind = soleSegmentType(src);
    if (kind === 'dialogue') return [{ type: 'dialogue', text: src.slice(1, -1).trim() }];
    if (kind === 'thought') {
        if (ASTERISK_THOUGHT_TOKEN_RE.test(src)) {
            return [{ type: 'action', text: stripAsteriskThought(src) }];
        }
        return [{ type: 'thought', text: stripUserThoughtQuotes(src) }];
    }
    if (kind === 'action_emphasis') return [{ type: 'action_emphasis', text: src.slice(2, -2).trim() }];
    if (kind === 'action') return [{ type: 'action', text: src.slice(1, -1).trim() }];
    return [{ type: 'narration', text: src }];
}

export function parseUserInputSegments(input, markers) {
    const src = String(input || '').trim();
    if (!src) return [];
    const table = markers != null ? normalizeProseMarkers(markers) : DEFAULT_PROSE_MARKERS;
    if (!isSimpleProseMarkers(table)) return parseCustomSegments(src, table);
    return parseDefaultSegments(src, table);
}

export function segmentsHaveMarkup(segments, body, markers) {
    if (segments.length > 1) return true;
    const gapRole = unmarkedProseRole(markers);
    if (segments[0] && segments[0].type !== gapRole) return true;
    const table = markers != null ? normalizeProseMarkers(markers) : DEFAULT_PROSE_MARKERS;
    if (isSimpleProseMarkers(table)) return /[\u0022\u201c\u00ab*]/.test(body);
    const hint = [];
    for (const role of Object.keys(table)) {
        const { open, close } = wrapPair(table[role] || '');
        hint.push(open, close);
    }
    const blob = hint.join('');
    return [...blob].some((ch) => body.includes(ch));
}
