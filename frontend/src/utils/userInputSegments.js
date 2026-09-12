/**
 * Split player input into narration / action / thought / dialogue segments.
 *
 * Conventions (left-to-right, no nesting):
 * - plain text → narration
 * - "..." → dialogue
 * - *"..."* → thought (SillyTavern)
 * - '...' → thought (legacy)
 * - *...* → action / description
 * - **...** → emphasized action
 */

const USER_TOKEN_RE = new RegExp(
    String.raw`([\u0022\u201c\u00ab][^\u0022\u201d\u00bb]+[\u0022\u201d\u00bb]|(?<=^|\s)(?:'(?:[^']|'[a-zA-Z])*'|\u2018(?:[^\u2018\u2019]|'[a-zA-Z])*\u2019)|\*[\u0022\u201c][^\u0022\u201d*]+[\u0022\u201d]\*|\*\*[^*]+\*\*|\*[^*]+\*)`,
    'gi',
);

const DIALOGUE_TOKEN_RE = /^[\u0022\u201c\u00ab][^\u0022\u201d\u00bb]+[\u0022\u201d\u00bb]$/;
const THOUGHT_TOKEN_RE = /^(?:'(?:[^']|'[a-zA-Z])*'|\u2018(?:[^\u2018\u2019]|'[a-zA-Z])*\u2019)$/;
const ASTERISK_THOUGHT_TOKEN_RE = /^\*[\u0022\u201c][^\u0022\u201d*]+[\u0022\u201d]\*$/;
const ACTION_TOKEN_RE = /^\*[^*]+\*$/;
const ACTION_EMPHASIS_TOKEN_RE = /^\*\*[^*]+\*\*$/;

export function userBodyForPlay(raw, userName = '') {
    let t = String(raw || '').trim();
    if (t.startsWith('//')) t = t.slice(2).trim();
    const name = String(userName || '').trim();
    if (name) {
        const escaped = name.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
        t = t.replace(new RegExp(`^${escaped}\\s*:\\s*`, 'i'), '').trim();
    }
    if (/^[^:]+:\s*(?:['"\u2018\u201c*]|\*\*)/.test(t)) {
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

function soleSegmentType(src) {
    const t = String(src || '').trim();
    if (DIALOGUE_TOKEN_RE.test(t)) return 'dialogue';
    if (ASTERISK_THOUGHT_TOKEN_RE.test(t)) return 'thought';
    if (THOUGHT_TOKEN_RE.test(t)) return 'thought';
    if (ACTION_EMPHASIS_TOKEN_RE.test(t)) return 'action_emphasis';
    if (ACTION_TOKEN_RE.test(t)) return 'action';
    return 'narration';
}

function segmentFromToken(tok) {
    const t = String(tok || '').trim();
    if (ACTION_EMPHASIS_TOKEN_RE.test(t)) {
        return { type: 'action_emphasis', text: t.slice(2, -2).trim() };
    }
    if (ASTERISK_THOUGHT_TOKEN_RE.test(t)) {
        return { type: 'thought', text: stripUserThoughtQuotes(t) };
    }
    if (ACTION_TOKEN_RE.test(t)) {
        return { type: 'action', text: t.slice(1, -1).trim() };
    }
    if (DIALOGUE_TOKEN_RE.test(t)) {
        return { type: 'dialogue', text: t.slice(1, -1).trim() };
    }
    if (THOUGHT_TOKEN_RE.test(t)) {
        return { type: 'thought', text: stripUserThoughtQuotes(t) };
    }
    return null;
}

function narrationFromGap(rawSlice, hasPrior) {
    const raw = String(rawSlice || '');
    if (!raw.trim()) return null;
    const text = raw.trim();
    if (hasPrior && /^\s/.test(raw)) {
        return { type: 'narration', text: ` ${text}` };
    }
    return { type: 'narration', text };
}

/** Insert a space between inline segments when glue would mash words together. */
export function needsSpaceBetweenSegments(prev, next) {
    if (!prev?.text || !next?.text) return false;
    if (/\s$/.test(prev.text)) return false;
    if (/^\s/.test(next.text)) return false;
    if (/^[,.;:!?)\]]/.test(next.text)) return false;
    return true;
}

export function parseUserInputSegments(input) {
    const src = String(input || '').trim();
    if (!src) return [];

    const out = [];
    let cursor = 0;
    let m;
    USER_TOKEN_RE.lastIndex = 0;
    while ((m = USER_TOKEN_RE.exec(src)) !== null) {
        const beforeSeg = narrationFromGap(src.slice(cursor, m.index), out.length > 0);
        if (beforeSeg) out.push(beforeSeg);

        const seg = segmentFromToken(m[0]);
        if (seg) out.push(seg);

        cursor = m.index + m[0].length;
    }
    const afterSeg = narrationFromGap(src.slice(cursor), out.length > 0);
    if (afterSeg) out.push(afterSeg);

    if (out.length) return out;

    const kind = soleSegmentType(src);
    if (kind === 'dialogue') return [{ type: 'dialogue', text: src.slice(1, -1).trim() }];
    if (kind === 'thought') return [{ type: 'thought', text: stripUserThoughtQuotes(src) }];
    if (kind === 'action_emphasis') return [{ type: 'action_emphasis', text: src.slice(2, -2).trim() }];
    if (kind === 'action') return [{ type: 'action', text: src.slice(1, -1).trim() }];
    return [{ type: 'narration', text: src }];
}
