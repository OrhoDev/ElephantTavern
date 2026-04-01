export default function UserAction({ text, userName }) {
    const t = text.trim();
    const raw = t.replace(/^[^:]+:\s*/, '').trim();

    const parseSegments = (input) => {
        const src = String(input || '').trim();
        if (!src) return [];
        const tokenRe = /(\*\*[^*]+\*\*|\*[^*]+\*|["“«][^"”»]+["”»])/g;
        const out = [];
        let cursor = 0;
        let m;
        while ((m = tokenRe.exec(src)) !== null) {
            const before = src.slice(cursor, m.index).trim();
            if (before) out.push({ type: 'action', text: before });

            const tok = m[0].trim();
            if (/^\*\*[^*]+\*\*$/.test(tok)) out.push({ type: 'action_emphasis', text: tok.slice(2, -2).trim() });
            else if (/^\*[^*]+\*$/.test(tok)) out.push({ type: 'thought', text: tok.slice(1, -1).trim() });
            else if (/^["“«][^"”»]+["”»]$/.test(tok)) out.push({ type: 'dialogue', text: tok.slice(1, -1).trim() });

            cursor = m.index + m[0].length;
        }
        const after = src.slice(cursor).trim();
        if (after) out.push({ type: 'action', text: after });
        return out.length ? out : [{ type: 'action', text: src }];
    };

    const segments = parseSegments(raw);

    if (segments.length > 1) {
        const init = (userName || 'U').slice(0, 2).toUpperCase();
        return (
            <div className="flow-clear" style={{ display: 'grid', gap: '0.45rem' }}>
                {segments.map((seg, idx) => {
                    if (seg.type === 'dialogue') {
                        return (
                            <div key={idx} className="portrait-unit portrait-unit-left apo">
                                <div className="portrait-bubble">
                                    <span className="spk">{userName || 'You'}</span>
                                    <p>{seg.text}</p>
                                </div>
                                <div className="portrait-head" style={{ background: '#222' }}>
                                    <span className="portrait-init">{init}</span>
                                </div>
                            </div>
                        );
                    }
                    if (seg.type === 'thought') {
                        return (
                            <div key={idx} className="p-tho asl">
                                <span className="tl">Your thought</span>
                                <p>'{seg.text}'</p>
                            </div>
                        );
                    }
                    if (seg.type === 'action_emphasis') {
                        return (
                            <div key={idx} className="p-imp ash">
                                <div className="speedlines" />
                                <span>{seg.text}</span>
                            </div>
                        );
                    }
                    return (
                        <div key={idx} className="p-user-action asl">
                            <span className="ua-label">Your action</span>
                            <h2>{seg.text}</h2>
                        </div>
                    );
                })}
            </div>
        );
    }

    // "quoted text" or «guillemets» → speech bubble (right side, user)
    const quotedMatch = raw.match(/^["«](.+?)["»]$/) || raw.match(/^([A-Za-z][A-Za-zÀ-ÿ\s\-]+):\s*["«](.+?)["»]$/);
    if (quotedMatch) {
        const speech = quotedMatch[2] || quotedMatch[1];
        const init = (userName || 'U').slice(0, 2).toUpperCase();
        return (
            <div className="flow-clear">
                <div className="portrait-unit portrait-unit-left apo">
                    <div className="portrait-bubble">
                        <span className="spk">{userName || 'You'}</span>
                        <p>{speech}</p>
                    </div>
                    <div className="portrait-head" style={{ background: '#222' }}>
                        <span className="portrait-init">{init}</span>
                    </div>
                </div>
            </div>
        );
    }

    // **action text** → bold action panel
    const actionMatch = raw.match(/^\*{2}(.+?)\*{2}$/);
    if (actionMatch) {
        return (
            <div className="flow-clear">
                <div className="p-imp ash">
                    <div className="speedlines" />
                    <span>{actionMatch[1]}</span>
                </div>
            </div>
        );
    }

    // *thought text* → thought panel
    const thoughtMatch = raw.match(/^\*(.+?)\*$/);
    if (thoughtMatch) {
        return (
            <div className="flow-clear">
                <div className="p-tho asl">
                    <span className="tl">Your thought</span>
                    <p>'{thoughtMatch[1]}'</p>
                </div>
            </div>
        );
    }

    // Plain text → subtle action label
    const clean = raw.replace(/^"|"$/g, '').trim();
    return (
        <div className="flow-clear">
            <div className="p-user-action asl">
                <span className="ua-label">Your action</span>
                <h2>{clean}</h2>
            </div>
        </div>
    );
}
