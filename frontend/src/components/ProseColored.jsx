import { useMemo } from 'react';
import {
    DEFAULT_PROSE_MARKERS,
    isSimpleProseMarkers,
    normalizeProseMarkers,
    wrapPair,
} from '../utils/proseMarkers';

function splitMarkdown(src) {
    const out = [];
    let cursor = 0;
    const re = /(\*\*[^*]+\*\*|\*[^*]+\*)/g;
    let m;
    while ((m = re.exec(src)) !== null) {
        if (m.index > cursor) out.push({ type: 'plain', text: src.slice(cursor, m.index) });
        const tok = m[0];
        if (/^\*\*[^*]+\*\*$/.test(tok)) out.push({ type: 'impact', text: tok.slice(2, -2) });
        else out.push({ type: 'asterisk', text: tok.slice(1, -1) });
        cursor = m.index + tok.length;
    }
    if (cursor < src.length) out.push({ type: 'plain', text: src.slice(cursor) });
    return out.length ? out : [{ type: 'plain', text: src }];
}

function splitDoubleQuotes(src) {
    const out = [];
    let cursor = 0;
    const re = /"([^"]*)"/g;
    let m;
    while ((m = re.exec(src)) !== null) {
        if (m.index > cursor) out.push({ type: 'plain', text: src.slice(cursor, m.index) });
        out.push({ type: 'dquote', text: m[1], open: '"', close: '"' });
        cursor = m.index + m[0].length;
    }
    if (cursor < src.length) out.push({ type: 'plain', text: src.slice(cursor) });
    return out.length ? out : [{ type: 'plain', text: src }];
}

/** Inner thought span: any run that isn't a closer, plus contraction apostrophes (`won't`, `I'll`). */
const THOUGHT_INNER = "(?:[^'\\n]|'[a-zA-Z]){2,}";
const CURLY_THOUGHT_INNER = "(?:[^\\u2018\\u2019\\n]|'[a-zA-Z]){2,}";
const SINGLE_THOUGHT_RE = new RegExp(
    `(^|[\\s([{])(?:'(${THOUGHT_INNER})'|\\u2018(${CURLY_THOUGHT_INNER})\\u2019)(?=[\\s)\\]},.:;!?\\u2014…]|$)`,
    'g',
);

function splitSingleQuotes(src) {
    const out = [];
    let cursor = 0;
    const re = new RegExp(SINGLE_THOUGHT_RE.source, SINGLE_THOUGHT_RE.flags);
    let m;
    while ((m = re.exec(src)) !== null) {
        if (m.index > cursor) out.push({ type: 'plain', text: src.slice(cursor, m.index) });
        const lead = m[1];
        if (lead) out.push({ type: 'plain', text: lead });
        const curly = Boolean(m[3]);
        out.push({
            type: 'squote',
            text: curly ? m[3] : m[2],
            open: curly ? '\u2018' : "'",
            close: curly ? '\u2019' : "'",
        });
        cursor = m.index + m[0].length;
    }
    if (cursor < src.length) out.push({ type: 'plain', text: src.slice(cursor) });
    return out.length ? out : [{ type: 'plain', text: src }];
}

function asPlainQuote(seg) {
    if (seg.type === 'dquote') return `${seg.open ?? '"'}${seg.text}${seg.close ?? '"'}`;
    if (seg.type === 'squote') return `${seg.open ?? "'"}${seg.text}${seg.close ?? "'"}`;
    return seg.text;
}

function roleTokenType(role) {
    if (role === 'dialogue') return 'dquote';
    if (role === 'thought') return 'squote';
    if (role === 'prose_emphasis' || role === 'action_emphasis') return 'impact';
    if (role === 'prose' || role === 'action') return 'asterisk';
    return 'plain';
}

function escapeRegExp(s) {
    return String(s || '').replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
}

function tokenizeCustom(src, markers, decorateQuotes) {
    const table = normalizeProseMarkers(markers);
    const specs = [];
    for (const role of ['thought', 'dialogue', 'action', 'narration']) {
        const { open, close } = wrapPair(table[role] || '');
        if (!open) continue;
        specs.push({ role, open, close });
    }
    specs.sort((a, b) => (b.open.length + b.close.length) - (a.open.length + a.close.length));
    const parts = specs.map((s) => {
        if (s.role === 'thought' && s.open === "'" && s.close === "'") {
            return `'(?:[^'\\n]|'[a-zA-Z]){2,}'`;
        }
        const inner = s.close.length === 1
            ? `[^${escapeRegExp(s.close)}]+`
            : `(?:(?!${escapeRegExp(s.close)}).)+?`;
        return `${escapeRegExp(s.open)}${inner}${escapeRegExp(s.close)}`;
    });
    if (!parts.length) return [{ type: 'plain', text: src }];
    const re = new RegExp(`(${parts.join('|')})`, 'g');
    const out = [];
    let cursor = 0;
    let m;
    while ((m = re.exec(src)) !== null) {
        if (m.index > cursor) out.push({ type: 'plain', text: src.slice(cursor, m.index) });
        const tok = m[0];
        const spec = specs.find((s) => tok.startsWith(s.open) && tok.endsWith(s.close));
        if (spec) {
            const type = roleTokenType(spec.role);
            const inner = tok.slice(spec.open.length, tok.length - spec.close.length);
            if (!decorateQuotes && (type === 'dquote' || type === 'squote')) {
                out.push({ type: 'plain', text: `${spec.open}${inner}${spec.close}` });
            } else {
                out.push({ type, text: inner, open: spec.open, close: spec.close });
            }
        } else {
            out.push({ type: 'plain', text: tok });
        }
        cursor = m.index + tok.length;
    }
    if (cursor < src.length) out.push({ type: 'plain', text: src.slice(cursor) });
    return out.length ? out : [{ type: 'plain', text: src }];
}

export function tokenizeProseRich(src, { decorateQuotes = true, markers } = {}) {
    const table = markers != null ? normalizeProseMarkers(markers) : DEFAULT_PROSE_MARKERS;
    const simple = isSimpleProseMarkers(table);
    if (!simple) {
        return tokenizeCustom(String(src ?? ''), table, decorateQuotes);
    }
    const flat = [];
    for (const seg of splitMarkdown(String(src ?? ''))) {
        if (seg.type !== 'plain') {
            flat.push(seg);
            continue;
        }
        for (const seg2 of splitDoubleQuotes(seg.text)) {
            if (seg2.type !== 'plain') {
                if (!decorateQuotes && (seg2.type === 'dquote' || seg2.type === 'squote')) {
                    flat.push({ type: 'plain', text: asPlainQuote(seg2) });
                    continue;
                }
                flat.push(seg2);
                continue;
            }
            if (simple) {
                flat.push(seg2);
            } else {
                const singles = splitSingleQuotes(seg2.text);
                if (!decorateQuotes) {
                    for (const seg3 of singles) {
                        if (seg3.type === 'dquote' || seg3.type === 'squote') {
                            flat.push({ type: 'plain', text: asPlainQuote(seg3) });
                        } else {
                            flat.push(seg3);
                        }
                    }
                } else {
                    flat.push(...singles);
                }
            }
        }
    }
    return flat;
}

export default function ProseColored({ text, className = '', decorateQuotes = true, markers }) {
    const resolved = markers || DEFAULT_PROSE_MARKERS;
    const simple = isSimpleProseMarkers(resolved);
    const segments = useMemo(
        () => tokenizeProseRich(text, { decorateQuotes, markers: resolved }),
        [text, decorateQuotes, resolved],
    );

    return (
        <span className={`prose-colored${simple ? ' prose-colored--simple' : ''} ${className}`.trim()}>
            {segments.map((s, i) => {
                if (s.type === 'impact') {
                    return (
                        <span key={i} className="prose-impact">
                            {s.text}
                        </span>
                    );
                }
                if (s.type === 'asterisk') {
                    return (
                        <span key={i} className="prose-asterisk">
                            {s.text}
                        </span>
                    );
                }
                if (s.type === 'dquote') {
                    const open = s.open ?? '"';
                    const close = s.close ?? '"';
                    return (
                        <span key={i} className="prose-dquote">
                            <span aria-hidden className="prose-quote-mark">
                                {open}
                            </span>
                            {s.text}
                            <span aria-hidden className="prose-quote-mark">
                                {close}
                            </span>
                        </span>
                    );
                }
                if (s.type === 'squote') {
                    const open = s.open ?? "'";
                    const close = s.close ?? "'";
                    return (
                        <span key={i} className="prose-squote">
                            <span aria-hidden className="prose-quote-mark">
                                {open}
                            </span>
                            {s.text}
                            <span aria-hidden className="prose-quote-mark">
                                {close}
                            </span>
                        </span>
                    );
                }
                return <span key={i}>{s.text}</span>;
            })}
        </span>
    );
}
