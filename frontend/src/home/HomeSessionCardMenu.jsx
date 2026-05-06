import { useEffect, useRef, useState } from 'react';
import GhostButton from '../components/ui/GhostButton';

function SessionOverflowMenu({ disabled, onOpenChange, onRename, onExport, onDelete }) {
    const [open, setOpen] = useState(false);
    const rootRef = useRef(null);

    useEffect(() => {
        onOpenChange?.(open);
    }, [open, onOpenChange]);

    useEffect(() => {
        if (!open) return;
        const onDoc = (e) => {
            if (rootRef.current && !rootRef.current.contains(e.target)) setOpen(false);
        };
        document.addEventListener('mousedown', onDoc);
        return () => document.removeEventListener('mousedown', onDoc);
    }, [open]);

    const stopCard = (e) => {
        e.stopPropagation();
    };

    return (
        <div
            className="et-home-session-menu"
            ref={rootRef}
            onClick={stopCard}
            onMouseDown={stopCard}
            onPointerDown={stopCard}
        >
            <GhostButton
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
                <span className="et-sr-only">Session options</span>
            </GhostButton>
            {open ? (
                <div
                    className="et-home-session-menu__panel"
                    role="menu"
                    onMouseDown={stopCard}
                    onPointerDown={stopCard}
                >
                    <button
                        type="button"
                        role="menuitem"
                        className="et-home-session-menu__item"
                        onClick={() => {
                            setOpen(false);
                            onRename?.();
                        }}
                    >
                        Rename…
                    </button>
                    <button
                        type="button"
                        role="menuitem"
                        className="et-home-session-menu__item"
                        onClick={() => {
                            setOpen(false);
                            onExport?.();
                        }}
                    >
                        Export JSON
                    </button>
                    <button
                        type="button"
                        role="menuitem"
                        className="et-home-session-menu__item et-home-session-menu__item--danger"
                        onClick={() => {
                            setOpen(false);
                            onDelete?.();
                        }}
                    >
                        Delete
                    </button>
                </div>
            ) : null}
        </div>
    );
}

/**
 * Session card + overflow menu. Menu sits above the card (stacking) and only shows on hover,
 * or while the dropdown is open (`--menu-open`).
 */
export default function HomeSessionCardShell({ className = '', menuDisabled, onRename, onExport, onDelete, children }) {
    const [menuOpen, setMenuOpen] = useState(false);
    return (
        <div
            className={`et-home-session-card-wrap ${className} ${menuOpen ? 'et-home-session-card-wrap--menu-open' : ''}`.trim()}
        >
            {children}
            <SessionOverflowMenu
                disabled={menuDisabled}
                onOpenChange={setMenuOpen}
                onRename={onRename}
                onExport={onExport}
                onDelete={onDelete}
            />
        </div>
    );
}
