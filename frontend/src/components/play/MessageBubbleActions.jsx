import { useCallback, useEffect, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import GhostButton from '../ui/GhostButton';
import { Icons } from '../ui/Icons';

const PANEL_MIN_WIDTH = 168;

export default function MessageBubbleActions({
    disabled = false,
    onCopy,
    onDelete,
    copyTitle: _copyTitle = 'Copy message',
    deleteTitle: _deleteTitle = 'Delete turn',
    portraitVisible = true,
    hasPortraitOverride = false,
    portraitToggleLabel,
    portraitChangeLabel,
    portraitResetLabel,
    onTogglePortrait,
    onChangePortrait,
    onResetPortrait,
}) {
    const [open, setOpen] = useState(false);
    const [panelPos, setPanelPos] = useState(null);
    const rootRef = useRef(null);
    const triggerRef = useRef(null);
    const panelRef = useRef(null);
    const fileRef = useRef(null);

    const hasMenu = onCopy || onDelete || onTogglePortrait || onChangePortrait || onResetPortrait;

    const updatePanelPos = useCallback(() => {
        const el = triggerRef.current;
        if (!el) return;
        const rect = el.getBoundingClientRect();
        const gap = 4;
        let left = rect.right - PANEL_MIN_WIDTH;
        const maxLeft = window.innerWidth - PANEL_MIN_WIDTH - 8;
        left = Math.min(Math.max(left, 8), maxLeft);
        setPanelPos({ top: rect.bottom + gap, left });
    }, []);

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

    if (!hasMenu) return null;

    const run = (fn) => (e) => {
        e.stopPropagation();
        setOpen(false);
        fn?.();
    };

    const menuPanel = open && panelPos
        ? createPortal(
            <div
                ref={panelRef}
                className="et-msg-overflow-menu et-combobox__panel"
                role="menu"
                style={{ position: 'fixed', top: panelPos.top, left: panelPos.left, minWidth: PANEL_MIN_WIDTH, zIndex: 'var(--z-overlay)' }}
            >
                {onCopy ? (
                    <GhostButton type="button" className="et-combobox__item et-msg-overflow-menu__item" role="menuitem" disabled={disabled} onClick={run(onCopy)}>
                        Copy message
                    </GhostButton>
                ) : null}
                {onTogglePortrait ? (
                    <GhostButton type="button" className="et-combobox__item et-msg-overflow-menu__item" role="menuitem" disabled={disabled} onClick={run(onTogglePortrait)}>
                        {portraitToggleLabel || (portraitVisible ? 'Hide portrait' : 'Show portrait')}
                    </GhostButton>
                ) : null}
                {onChangePortrait ? (
                    <GhostButton
                        type="button"
                        className="et-combobox__item et-msg-overflow-menu__item"
                        role="menuitem"
                        disabled={disabled}
                        onClick={(e) => {
                            e.stopPropagation();
                            setOpen(false);
                            fileRef.current?.click();
                        }}
                    >
                        {portraitChangeLabel || 'Change portrait…'}
                    </GhostButton>
                ) : null}
                {hasPortraitOverride && onResetPortrait ? (
                    <GhostButton type="button" className="et-combobox__item et-msg-overflow-menu__item" role="menuitem" disabled={disabled} onClick={run(onResetPortrait)}>
                        {portraitResetLabel || 'Reset portrait'}
                    </GhostButton>
                ) : null}
                {onDelete ? (
                    <GhostButton type="button" className="et-combobox__item et-msg-overflow-menu__item et-msg-overflow-menu__item--danger" role="menuitem" disabled={disabled} onClick={run(onDelete)}>
                        Delete turn
                    </GhostButton>
                ) : null}
            </div>,
            document.body,
        )
        : null;

    return (
        <div className="et-msg-bubble-actions" ref={rootRef} role="group" aria-label="Message actions">
            <input
                ref={fileRef}
                type="file"
                accept="image/*"
                className="et-sr-only"
                tabIndex={-1}
                aria-hidden
                onChange={(e) => {
                    const file = e.target.files?.[0];
                    e.target.value = '';
                    if (!file || !onChangePortrait) return;
                    const reader = new FileReader();
                    reader.onload = () => {
                        const url = typeof reader.result === 'string' ? reader.result : '';
                        if (url) onChangePortrait(url);
                    };
                    reader.readAsDataURL(file);
                }}
            />
            <GhostButton
                ref={triggerRef}
                type="button"
                className="et-draft-btn et-draft-btn--icon et-msg-bubble-actions__btn"
                disabled={disabled}
                title="Message options"
                aria-label="Message options"
                aria-haspopup="menu"
                aria-expanded={open}
                onClick={(e) => {
                    e.stopPropagation();
                    setOpen((o) => !o);
                }}
            >
                <Icons.MoreHorizontal className="et-draft-icon" aria-hidden />
            </GhostButton>
            {menuPanel}
        </div>
    );
}
