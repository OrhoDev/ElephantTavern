import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import GhostButton from '../components/ui/GhostButton';

const PANEL_MIN_WIDTH = 152;
const PANEL_VIEWPORT_MARGIN = 8;

function SessionOverflowMenu({ disabled, onOpenChange, items, onRename, onExport, onDelete }) {
    const [open, setOpen] = useState(false);
    const [panelPos, setPanelPos] = useState(null);
    const rootRef = useRef(null);
    const triggerRef = useRef(null);
    const panelRef = useRef(null);

    const menuItems = useMemo(() => {
        if (Array.isArray(items) && items.length) {
            return items.filter((it) => it && typeof it.onClick === 'function' && it.label);
        }
        const fallback = [];
        if (onRename) fallback.push({ id: 'rename', label: 'Rename…', onClick: onRename });
        if (onExport) fallback.push({ id: 'export', label: 'Export JSON', onClick: onExport });
        if (onDelete) fallback.push({ id: 'delete', label: 'Delete', onClick: onDelete, danger: true });
        return fallback;
    }, [items, onRename, onExport, onDelete]);

    const updatePanelPos = useCallback(() => {
        const el = triggerRef.current;
        if (!el) return;
        const rect = el.getBoundingClientRect();
        const gap = 4;
        let left = rect.right - PANEL_MIN_WIDTH;
        const maxLeft = window.innerWidth - PANEL_MIN_WIDTH - PANEL_VIEWPORT_MARGIN;
        left = Math.min(Math.max(left, PANEL_VIEWPORT_MARGIN), maxLeft);
        setPanelPos({ top: rect.bottom + gap, left });
    }, []);

    useEffect(() => {
        onOpenChange?.(open);
    }, [open, onOpenChange]);

    useEffect(() => {
        if (!open) {
            setPanelPos(null);
            return;
        }
        updatePanelPos();
        window.addEventListener('resize', updatePanelPos);
        window.addEventListener('scroll', updatePanelPos, true);
        return () => {
            window.removeEventListener('resize', updatePanelPos);
            window.removeEventListener('scroll', updatePanelPos, true);
        };
    }, [open, updatePanelPos]);

    useEffect(() => {
        if (!open) return;
        const onDoc = (e) => {
            const t = e.target;
            if (rootRef.current?.contains(t)) return;
            if (panelRef.current?.contains(t)) return;
            setOpen(false);
        };
        document.addEventListener('mousedown', onDoc);
        return () => document.removeEventListener('mousedown', onDoc);
    }, [open]);

    const stopCard = (e) => {
        e.stopPropagation();
    };

    if (!menuItems.length) return null;

    return (
        <div
            className="et-home-session-menu"
            ref={rootRef}
            onClick={stopCard}
            onMouseDown={stopCard}
            onPointerDown={stopCard}
        >
            <GhostButton
                ref={triggerRef}
                type="button"
                className="et-home-session-menu__trigger"
                aria-haspopup="menu"
                aria-expanded={open}
                disabled={disabled}
                onMouseDown={stopCard}
                onPointerDown={stopCard}
                onClick={(e) => {
                    stopCard(e);
                    e.preventDefault();
                    setOpen((o) => !o);
                }}
            >
                <span aria-hidden className="et-home-session-menu__dots">
                    ⋮
                </span>
                <span className="et-sr-only">Card options</span>
            </GhostButton>
            {open && panelPos
                ? createPortal(
                    <div
                        ref={panelRef}
                        className="et-home-session-menu__panel et-home-session-menu__panel--fixed"
                        role="menu"
                        style={{ top: panelPos.top, left: panelPos.left }}
                        onMouseDown={stopCard}
                        onPointerDown={stopCard}
                    >
                        {menuItems.map((it) => (
                            <button
                                key={it.id || it.label}
                                type="button"
                                role="menuitem"
                                className={`et-home-session-menu__item${it.danger ? ' et-home-session-menu__item--danger' : ''}`}
                                onClick={() => {
                                    setOpen(false);
                                    it.onClick?.();
                                }}
                            >
                                {it.label}
                            </button>
                        ))}
                    </div>,
                    document.body,
                )
                : null}
        </div>
    );
}

/**
 * Card + overflow menu. Menu sits above the card (stacking) and only shows on hover,
 * or while the dropdown is open (`--menu-open`).
 */
export default function HomeSessionCardShell({
    className = '',
    menuDisabled,
    items,
    onRename,
    onExport,
    onDelete,
    children,
}) {
    const [menuOpen, setMenuOpen] = useState(false);
    return (
        <div
            className={`et-home-session-card-wrap ${className} ${menuOpen ? 'et-home-session-card-wrap--menu-open' : ''}`.trim()}
        >
            {children}
            <SessionOverflowMenu
                disabled={menuDisabled}
                onOpenChange={setMenuOpen}
                items={items}
                onRename={onRename}
                onExport={onExport}
                onDelete={onDelete}
            />
        </div>
    );
}
