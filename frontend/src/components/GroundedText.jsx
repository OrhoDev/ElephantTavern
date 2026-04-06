import { useMemo, useState, useLayoutEffect } from 'react';
import { createPortal } from 'react-dom';

function findCharacter(characters, fragment) {
    const l = fragment.toLowerCase();
    return characters.find((c) => (c.name || '').toLowerCase() === l);
}

function inventoryPreview(c) {
    const inv = c?.state?.inventory;
    if (!Array.isArray(inv) || !inv.length) return 'Inventory: (empty)';
    const bits = inv.slice(0, 4).map((it) => {
        const n = it.name || it.id || '?';
        const q = it.qty && it.qty !== 1 ? ` ×${it.qty}` : '';
        return `${n}${q}`;
    });
    const more = inv.length > 4 ? ` +${inv.length - 4} more` : '';
    return `Inventory: ${bits.join(', ')}${more}`;
}

function splitByCharacterNames(text, names) {
    if (!text || !names.length) return [{ type: 'text', value: text }];
    const escaped = names.map((n) => n.replace(/[.*+?^${}()|[\]\\]/g, '\\$&'));
    const re = new RegExp(`(${escaped.join('|')})`, 'gi');
    const parts = [];
    let last = 0;
    let m;
    while ((m = re.exec(text)) !== null) {
        if (m.index > last) parts.push({ type: 'text', value: text.slice(last, m.index) });
        parts.push({ type: 'entity', value: m[0] });
        last = m.index + m[0].length;
    }
    if (last < text.length) parts.push({ type: 'text', value: text.slice(last) });
    return parts.length ? parts : [{ type: 'text', value: text }];
}

export default function GroundedText({ text, characters = [], as: Component = 'span', className = '' }) {
    const [hover, setHover] = useState(null);
    const [tipPos, setTipPos] = useState({ top: 0, left: 0 });

    const names = useMemo(
        () =>
            [...(characters || [])]
                .map((c) => c.name)
                .filter(Boolean)
                .sort((a, b) => b.length - a.length),
        [characters],
    );

    const parts = useMemo(() => splitByCharacterNames(String(text || ''), names), [text, names]);

    useLayoutEffect(() => {
        if (!hover?.el) return;
        const r = hover.el.getBoundingClientRect();
        setTipPos({
            left: Math.min(window.innerWidth - 268, Math.max(6, r.left + r.width / 2 - 130)),
            top: Math.max(6, r.top - 8),
        });
    }, [hover]);

    const popover =
        hover &&
        hover.ch &&
        createPortal(
            <div
                className="grounding-popover"
                style={{ position: 'fixed', left: tipPos.left, top: tipPos.top, transform: 'translateY(-100%)', zIndex: 9999 }}
                role="tooltip"
            >
                {(() => {
                    const st = hover.ch.state?.stats || {};
                    const conds = [...(hover.ch.state?.conditions || [])].slice(0, 4).join(', ') || '—';
                    return (
                        <>
                            <div className="gp-title">{hover.ch.name}</div>
                            <div className="gp-row">
                                <span className="gp-k">HP</span>
                                <span className="gp-v">
                                    {st.hp ?? '—'} / {st.max_hp ?? '—'}
                                </span>
                            </div>
                            <div className="gp-row">
                                <span className="gp-k">Resource</span>
                                <span className="gp-v">
                                    {st.energy ?? '—'} / {st.max_energy ?? '—'}
                                </span>
                            </div>
                            <div className="gp-row gp-conds">
                                <span className="gp-k">Conditions</span>
                                <span className="gp-v">{conds}</span>
                            </div>
                            <div className="gp-inv">{inventoryPreview(hover.ch)}</div>
                            <div className="gp-hint">Session state</div>
                        </>
                    );
                })()}
            </div>,
            document.body,
        );

    const nodes = parts.map((p, i) => {
        if (p.type === 'text') {
            return (
                <Component key={i} className={className}>
                    {p.value}
                </Component>
            );
        }
        const ch = findCharacter(characters, p.value);
        if (!ch) {
            return (
                <Component key={i} className={className}>
                    {p.value}
                </Component>
            );
        }
        return (
            <span
                key={i}
                className="grounded-entity"
                onMouseEnter={(e) => setHover({ el: e.currentTarget, ch })}
                onMouseLeave={() => setHover(null)}
                role="button"
                tabIndex={0}
            >
                {p.value}
            </span>
        );
    });

    return (
        <span className="grounded-text-root">
            {nodes}
            {popover}
        </span>
    );
}
