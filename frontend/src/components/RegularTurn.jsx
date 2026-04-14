import { useMemo, useState, useEffect } from 'react';
import GroundedText from './GroundedText';
import CharacterHoverTip, { findCharacterByName } from './CharacterHoverTip';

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
                        <span
                            key={i}
                            style={{
                                fontWeight: 800,
                                fontSize: '1.08em',
                                letterSpacing: '.02em',
                                textTransform: 'uppercase',
                            }}
                        >
                            {p.text}
                        </span>
                    );
                }
                if (p.type === 'thought') {
                    return (
                        <span key={i} className="rt-inline-thought">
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

    if (turn.narration_text) {
        turn.narration_text
            .split('\n')
            .map((s) => s.trim())
            .filter(Boolean)
            .forEach((line) => {
                blocks.push({ kind: 'narration', text: line });
            });
    }
    return blocks;
}

function Portrait({ speaker, portraitMap }) {
    const url = portraitMap?.[(speaker || '').toLowerCase()] || null;
    if (url) {
        return (
            <img
                src={url}
                alt=""
                className="rt-portrait-img"
            />
        );
    }
    const init = (speaker || '?')
        .split(/\s+/)
        .map((w) => w[0])
        .join('')
        .slice(0, 2)
        .toUpperCase();
    return <span className="rt-portrait-fallback">{init}</span>;
}

function streamBlocks(blocks, totalLen) {
    let budget = totalLen;
    const finalBlocks = [];
    for (const b of blocks) {
        if (budget <= 0) break;
        if (b.text.length <= budget) {
            finalBlocks.push(b);
            budget -= b.text.length;
        } else {
            finalBlocks.push({ ...b, text: b.text.slice(0, budget) });
            break;
        }
    }
    return finalBlocks;
}

export default function RegularTurn({
    turn,
    idx,
    userChar,
    loading,
    portraitMap,
    characters = [],
    inPlay = false,
    isLatest = false,
}) {
    const blocks = useMemo(() => toBlocks(turn), [turn]);
    const userInput = turn?.user_input || '';
    
    // Typewriter streaming effect for the latest turn
    const totalChars = useMemo(() => blocks.reduce((acc, b) => acc + (b.text?.length || 0), 0), [blocks]);
    const [revealed, setRevealed] = useState(isLatest && !loading ? 0 : totalChars);

    useEffect(() => {
        if (isLatest && !loading && revealed < totalChars) {
            // Speed calculation: Faster string chunks for longer text
            const chunk = Math.max(1, Math.floor(totalChars / 90));
            const t = setInterval(() => {
                setRevealed(v => {
                    const next = v + chunk;
                    if (next >= totalChars) {
                        clearInterval(t);
                        return totalChars;
                    }
                    return next;
                });
            }, 10);
            return () => clearInterval(t);
        } else if (!isLatest || loading) {
            setRevealed(totalChars);
        }
    }, [isLatest, loading, revealed, totalChars]);

    const displayBlocks = isLatest && !loading && revealed < totalChars ? streamBlocks(blocks, revealed) : blocks;

    return (
        <div className={`regular-turn ${inPlay ? 'regular-turn--play' : ''}`}>
            <div className="rt-turn-label">TURN {idx + 1}</div>

            {!!userInput && (
                <div className="rt-user-line">
                    <strong>{userChar || 'You'}:</strong> <InlineStyled text={userInput} />
                </div>
            )}

            <div className="rt-blocks">
                {displayBlocks.map((b, i) => {
                    if (b.kind === 'impact') {
                        return (
                            <div key={i} className="rt-impact">
                                <InlineStyled text={`**${b.text}**`} />
                            </div>
                        );
                    }
                    if (b.kind === 'system') {
                        return (
                            <div key={i} className="rt-system">
                                {b.text}
                            </div>
                        );
                    }
                    if (b.kind === 'dialogue') {
                        const ch = findCharacterByName(characters, b.speaker);
                        const ident = (
                            <div className="rt-dialogue-ident">
                                <Portrait speaker={b.speaker} portraitMap={portraitMap} />
                                <span className="rt-dialogue-speaker">{b.speaker}</span>
                            </div>
                        );
                        return (
                            <div key={i} className="rt-dialogue-row">
                                {ch ? <CharacterHoverTip character={ch}>{ident}</CharacterHoverTip> : ident}
                                <div className="rt-dialogue-body">
                                    <GroundedText text={b.text} characters={characters} as="span" />
                                </div>
                            </div>
                        );
                    }
                    if (b.kind === 'thought') {
                        const ch = b.speaker ? findCharacterByName(characters, b.speaker) : null;
                        const ident = b.speaker ? (
                            <div className="rt-thought-ident">
                                <Portrait speaker={b.speaker} portraitMap={portraitMap} />
                                <span className="rt-thought-speaker">{b.speaker}</span>
                            </div>
                        ) : null;
                        return (
                            <div key={i} className={`rt-thought-row ${b.speaker ? 'rt-thought-row--with-speaker' : ''}`}>
                                {b.speaker ? (
                                    ch ? (
                                        <CharacterHoverTip character={ch}>{ident}</CharacterHoverTip>
                                    ) : (
                                        ident
                                    )
                                ) : null}
                                <div className="rt-thought-body">
                                    <InlineStyled text={`*${b.text}*`} />
                                </div>
                            </div>
                        );
                    }
                    return (
                        <div key={i} className="rt-narration">
                            <GroundedText text={b.text} characters={characters} as="span" />
                        </div>
                    );
                })}
                {loading && isLatest && <span className="rt-loading-caret">▌</span>}
            </div>
        </div>
    );
}
