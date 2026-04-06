import { useMemo } from 'react';
import GroundedText from './GroundedText';

function parseInline(text) {
    const src = String(text || '');
    const tokenRe = /(\*\*[^*]+\*\*|\*[^*]+\*)/g;
    const out = [];
    let cursor = 0;
    let m;
    while ((m = tokenRe.exec(src)) !== null) {
        const before = src.slice(cursor, m.index);
        if (before) out.push({ type: 'plain', text: before });
        const tok = m[0];
        if (/^\*\*[^*]+\*\*$/.test(tok)) out.push({ type: 'impact', text: tok.slice(2, -2) });
        else out.push({ type: 'thought', text: tok.slice(1, -1) });
        cursor = m.index + tok.length;
    }
    const tail = src.slice(cursor);
    if (tail) out.push({ type: 'plain', text: tail });
    return out.length ? out : [{ type: 'plain', text: src }];
}

function InlineStyled({ text }) {
    const parts = parseInline(text);
    return (
        <>
            {parts.map((p, i) => {
                if (p.type === 'impact') {
                    return (
                        <span key={i} style={{ fontWeight: 800, fontSize: '1.08em', letterSpacing: '.02em', textTransform: 'uppercase' }}>
                            {p.text}
                        </span>
                    );
                }
                if (p.type === 'thought') {
                    return (
                        <span key={i} style={{ fontStyle: 'italic', color: '#b8b8b8' }}>
                            {p.text}
                        </span>
                    );
                }
                return <span key={i}>{p.text}</span>;
            })}
        </>
    );
}

function toBlocks(turn) {
    const blocks = [];
    if (!turn) return blocks;

    const panels = turn.panels || [];
    if (panels.length) {
        for (const p of panels) {
            if (p.type === 'user_action') continue;
            if (p.type === 'dialogue') blocks.push({ kind: 'dialogue', speaker: p.speaker || 'NPC', text: p.text || '' });
            else if (p.type === 'thought') blocks.push({ kind: 'thought', speaker: p.speaker || null, text: p.text || '' });
            else if (p.type === 'impact' || p.type === 'exclamation') blocks.push({ kind: 'impact', text: p.text || '' });
            else if (p.type === 'system' || p.type === 'sys_event') blocks.push({ kind: 'system', text: p.text || '' });
            else if (p.type === 'narration' || p.type === 'explanation') blocks.push({ kind: 'narration', text: p.text || '' });
        }
        return blocks;
    }

    // Fallback path for older entries
    if (turn.narration_text) {
        turn.narration_text.split('\n').map(s => s.trim()).filter(Boolean).forEach(line => {
            blocks.push({ kind: 'narration', text: line });
        });
    }
    return blocks;
}

function Portrait({ speaker, portraitMap }) {
    const url = portraitMap?.[(speaker || '').toLowerCase()] || null;
    if (url) {
        return <img src={url} alt={speaker} style={{ width: 30, height: 30, borderRadius: '50%', objectFit: 'cover', border: '1px solid #333' }} />;
    }
    const init = (speaker || '?').slice(0, 2).toUpperCase();
    return (
        <div style={{ width: 30, height: 30, borderRadius: '50%', border: '1px solid #333', background: '#1a1a1a', color: '#ddd', display: 'grid', placeItems: 'center', fontSize: '.65rem' }}>
            {init}
        </div>
    );
}

export default function RegularTurn({ turn, idx, userChar, loading, portraitMap, characters = [] }) {
    const blocks = useMemo(() => toBlocks(turn), [turn]);
    const userInput = turn?.user_input || '';

    return (
        <div className="regular-turn" style={{ marginBottom: '1rem', border: '2px solid #1a1a1a', background: '#0a0a0a', padding: '1rem' }}>
            <div style={{ color: '#8e8e8e', fontSize: '.68rem', marginBottom: '.45rem', letterSpacing: '.08em' }}>
                TURN {idx + 1}
            </div>

            {!!userInput && (
                <div style={{ color: '#d2d2d2', fontSize: '1rem', marginBottom: '.75rem', lineHeight: 1.55 }}>
                    <strong>{userChar || 'You'}:</strong> <InlineStyled text={userInput} />
                </div>
            )}

            <div style={{ display: 'grid', gap: '.55rem', color: '#f2f2f2', lineHeight: 1.65, fontSize: '1.02rem' }}>
                {blocks.map((b, i) => {
                    if (b.kind === 'impact') {
                        return (
                            <div key={i} style={{ borderLeft: '4px solid #fff', padding: '.35rem .6rem', background: '#111' }}>
                                <InlineStyled text={`**${b.text}**`} />
                            </div>
                        );
                    }
                    if (b.kind === 'system') {
                        return (
                            <div key={i} style={{ color: '#a5a5a5', fontSize: '.88rem', borderLeft: '2px solid #666', paddingLeft: '.5rem' }}>
                                {b.text}
                            </div>
                        );
                    }
                    if (b.kind === 'dialogue') {
                        return (
                            <div key={i} style={{ display: 'grid', gridTemplateColumns: '30px 1fr', gap: '.55rem', alignItems: 'start', background: '#0f0f0f', border: '1px solid #202020', padding: '.5rem .55rem' }}>
                                <Portrait speaker={b.speaker} portraitMap={portraitMap} />
                                <div>
                                    <div style={{ color: '#9ec7ff', fontSize: '.72rem', letterSpacing: '.08em', textTransform: 'uppercase', marginBottom: '.1rem' }}>
                                        {b.speaker}
                                    </div>
                                    <div>
                                        <GroundedText text={b.text} characters={characters} as="span" />
                                    </div>
                                </div>
                            </div>
                        );
                    }
                    if (b.kind === 'thought') {
                        return (
                            <div key={i} style={{ display: 'grid', gridTemplateColumns: b.speaker ? '30px 1fr' : '1fr', gap: '.55rem', alignItems: 'start', color: '#b8b8b8' }}>
                                {b.speaker ? <Portrait speaker={b.speaker} portraitMap={portraitMap} /> : null}
                                <div style={{ fontStyle: 'italic' }}>
                                    {b.speaker ? <span style={{ color: '#9a9a9a' }}>{b.speaker}: </span> : null}
                                    <InlineStyled text={`*${b.text}*`} />
                                </div>
                            </div>
                        );
                    }
                    return (
                        <div key={i}>
                            <GroundedText text={b.text} characters={characters} as="span" />
                        </div>
                    );
                })}
                {loading && <span style={{ opacity: 0.7 }}>▌</span>}
            </div>
        </div>
    );
}
