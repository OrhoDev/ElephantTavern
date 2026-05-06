import { useMemo } from 'react';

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
        out.push({ type: 'dquote', text: m[1] });
        cursor = m.index + m[0].length;
    }
    if (cursor < src.length) out.push({ type: 'plain', text: src.slice(cursor) });
    return out.length ? out : [{ type: 'plain', text: src }];
}

function splitSingleQuotes(src) {
    const out = [];
    let cursor = 0;
    const re = /(^|[\s([{])'([^'\n]{2,})'(?=[\s)\]},.:;!?]|$)/g;
    let m;
    while ((m = re.exec(src)) !== null) {
        if (m.index > cursor) out.push({ type: 'plain', text: src.slice(cursor, m.index) });
        const lead = m[1];
        if (lead) out.push({ type: 'plain', text: lead });
        out.push({ type: 'squote', text: m[2] });
        cursor = m.index + m[0].length;
    }
    if (cursor < src.length) out.push({ type: 'plain', text: src.slice(cursor) });
    return out.length ? out : [{ type: 'plain', text: src }];
}

export function tokenizeProseRich(src) {
    const flat = [];
    for (const seg of splitMarkdown(String(src ?? ''))) {
        if (seg.type !== 'plain') {
            flat.push(seg);
            continue;
        }
        for (const seg2 of splitDoubleQuotes(seg.text)) {
            if (seg2.type !== 'plain') {
                flat.push(seg2);
                continue;
            }
            flat.push(...splitSingleQuotes(seg2.text));
        }
    }
    return flat;
}

export default function ProseColored({ text, className = '' }) {
    const segments = useMemo(() => tokenizeProseRich(text), [text]);

    return (
        <span className={`prose-colored ${className}`.trim()}>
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
                    return (
                        <span key={i} className="prose-dquote">
                            <span aria-hidden className="prose-quote-mark">
                                "
                            </span>
                            {s.text}
                            <span aria-hidden className="prose-quote-mark">
                                "
                            </span>
                        </span>
                    );
                }
                if (s.type === 'squote') {
                    return (
                        <span key={i} className="prose-squote">
                            <span aria-hidden className="prose-quote-mark">
                                '
                            </span>
                            {s.text}
                            <span aria-hidden className="prose-quote-mark">
                                '
                            </span>
                        </span>
                    );
                }
                return <span key={i}>{s.text}</span>;
            })}
        </span>
    );
}
