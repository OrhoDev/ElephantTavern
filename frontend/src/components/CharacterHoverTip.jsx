import { useState, useLayoutEffect, useRef, useEffect, useCallback } from 'react';
import { createPortal } from 'react-dom';

const HOVER_CLOSE_MS = 200;

export function findCharacterByName(characters, name) {
    const l = String(name || '').trim().toLowerCase();
    if (!l) return undefined;
    const list = characters || [];
    const byName = list.find((c) => String(c.name || '').trim().toLowerCase() === l);
    if (byName) return byName;
    const byId = list.find((c) => String(c.character_id || '').trim().toLowerCase() === l);
    if (byId) return byId;
    const byFirst = list.find((c) => {
        const nm = String(c.name || '').trim().toLowerCase();
        const first = nm.split(/\s+/).filter(Boolean)[0] || '';
        return first.length >= 2 && first === l;
    });
    if (byFirst) return byFirst;

    let best = null;
    for (const c of list) {
        const nm = String(c.name || '').trim();
        if (!nm) continue;
        const nl = nm.toLowerCase();
        if (nl === l || nl.includes(l) || l.includes(nl)) {
            if (!best || nm.length > String(best.name || '').length) best = c;
        }
    }
    if (best) return best;

    const lastMatches = list.filter((c) => {
        const parts = String(c.name || '').trim().toLowerCase().split(/\s+/).filter(Boolean);
        const last = parts[parts.length - 1] || '';
        return last.length >= 3 && last === l;
    });
    if (lastMatches.length === 1) return lastMatches[0];

    return undefined;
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

export default function CharacterHoverTip({ character, children, className = '', rootClassName = '' }) {
    const [open, setOpen] = useState(false);
    const [pos, setPos] = useState({ left: 0, top: 0, transform: 'translateY(-100%)' });
    const wrapRef = useRef(null);
    const popoverRef = useRef(null);
    const closeTimerRef = useRef(null);

    const clearCloseTimer = useCallback(() => {
        if (closeTimerRef.current != null) {
            clearTimeout(closeTimerRef.current);
            closeTimerRef.current = null;
        }
    }, []);

    const scheduleClose = useCallback(() => {
        clearCloseTimer();
        closeTimerRef.current = window.setTimeout(() => {
            closeTimerRef.current = null;
            setOpen(false);
        }, HOVER_CLOSE_MS);
    }, [clearCloseTimer]);

    useEffect(() => () => clearCloseTimer(), [clearCloseTimer]);

    const reposition = useCallback(() => {
        const anchor = wrapRef.current;
        const pop = popoverRef.current;
        if (!anchor) return;
        const r = anchor.getBoundingClientRect();
        const w = pop?.offsetWidth ?? 260;
        const h = pop?.offsetHeight ?? 120;
        const pad = 8;
        let left = r.left + r.width / 2 - w / 2;
        left = Math.min(window.innerWidth - w - pad, Math.max(pad, left));
        const spaceBelow = window.innerHeight - r.bottom;
        const spaceAbove = r.top;
        const placeBelow = spaceBelow >= h + 6 || spaceBelow >= spaceAbove;
        const top = placeBelow ? r.bottom + 6 : r.top - 6;
        const transform = placeBelow ? 'none' : 'translateY(-100%)';
        setPos({ left, top, transform });
    }, []);

    useLayoutEffect(() => {
        if (!open) return;
        reposition();
    }, [open, reposition]);

    useEffect(() => {
        if (!open) return undefined;
        const onReflow = () => reposition();
        window.addEventListener('scroll', onReflow, true);
        window.addEventListener('resize', onReflow);
        return () => {
            window.removeEventListener('scroll', onReflow, true);
            window.removeEventListener('resize', onReflow);
        };
    }, [open, reposition]);

    if (!character) {
        return <span className={className}>{children}</span>;
    }

    const st = character.state?.stats || {};
    const conds = [...(character.state?.conditions || [])].slice(0, 4).join(', ') || '-';

    const popover =
        open &&
        createPortal(
            <div
                ref={popoverRef}
                className="grounding-popover grounding-popover--play"
                style={{
                    position: 'fixed',
                    left: pos.left,
                    top: pos.top,
                    transform: pos.transform,
                    zIndex: 20000,
                }}
                role="tooltip"
                onMouseEnter={clearCloseTimer}
                onMouseLeave={scheduleClose}
            >
                <div className="gp-title">{character.name}</div>
                <div className="gp-row">
                    <span className="gp-k">HP</span>
                    <span className="gp-v">
                        {st.hp ?? '-'} / {st.max_hp ?? '-'}
                    </span>
                </div>
                <div className="gp-row">
                    <span className="gp-k">Resource</span>
                    <span className="gp-v">
                        {st.energy ?? st.ce ?? '-'} / {st.max_energy ?? st.max_ce ?? '-'}
                    </span>
                </div>
                <div className="gp-row gp-conds">
                    <span className="gp-k">Conditions</span>
                    <span className="gp-v">{conds}</span>
                </div>
                <div className="gp-inv">{inventoryPreview(character)}</div>
            </div>,
            document.body,
        );

    return (
        <span
            ref={wrapRef}
            className={`grounded-entity character-hover-tip ${rootClassName}`.trim()}
            onMouseEnter={() => {
                clearCloseTimer();
                setOpen(true);
            }}
            onMouseLeave={scheduleClose}
            onFocus={() => {
                clearCloseTimer();
                setOpen(true);
            }}
            onBlur={() => scheduleClose()}
            role="button"
            tabIndex={0}
        >
            <span className={className}>{children}</span>
            {popover}
        </span>
    );
}
