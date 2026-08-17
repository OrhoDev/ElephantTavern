import { useState, useLayoutEffect, useRef, useEffect, useCallback } from 'react';
import { createPortal } from 'react-dom';
import { inventoryItemHoverContent } from './inventoryUi';
import { statusEffectHoverContent } from '../../utils/statusUi';

const HOVER_CLOSE_MS = 200;

function hoverContentFor(it) {
    if (it?.kind === 'status') return statusEffectHoverContent(it);
    return inventoryItemHoverContent(it);
}

function ItemHoverBlocks({ items }) {
    const list = Array.isArray(items) ? items.filter(Boolean) : [];
    if (!list.length) return null;

    return list.map((it, index) => {
        const { title, description } = hoverContentFor(it);
        const key = it?.id || `${title}-${index}`;
        return (
            <div key={key} className={index > 0 ? 'gp-item-block' : undefined}>
                <div className="gp-title">{title}</div>
                {description ? <div className="gp-desc">{description}</div> : null}
            </div>
        );
    });
}

export default function ItemHoverTip({ item, items, children, className = '', ariaLabel = '' }) {
    const resolvedItems = items?.length ? items : item ? [item] : [];
    const [open, setOpen] = useState(false);
    const [pos, setPos] = useState({ left: 0, top: 0, transform: 'translateY(-100%)' });
    const wrapRef = useRef(null);
    const popoverRef = useRef(null);
    const closeTimerRef = useRef(null);

    const flatLabel =
        ariaLabel ||
        resolvedItems
            .map((it) => {
                const { title, description } = hoverContentFor(it);
                return description ? `${title} — ${description}` : title;
            })
            .join('; ');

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
    }, [clearCloseTimer, setOpen]);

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
    }, [setPos]);

    useLayoutEffect(() => {
        if (!open) return;
        reposition();
    }, [open, reposition, resolvedItems.length]);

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

    if (!resolvedItems.length) {
        return <div className={className}>{children}</div>;
    }

    const popover =
        open &&
        createPortal(
            <div
                ref={popoverRef}
                className="grounding-popover grounding-popover--play grounding-popover--item"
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
                <ItemHoverBlocks items={resolvedItems} />
            </div>,
            document.body,
        );

    return (
        <div
            ref={wrapRef}
            className={`item-hover-tip ${className}`.trim()}
            aria-label={flatLabel}
            tabIndex={0}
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
        >
            {children}
            {popover}
        </div>
    );
}
