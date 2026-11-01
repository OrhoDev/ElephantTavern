import './forge.css';
import { useEffect, useLayoutEffect, useRef } from 'react';
import { useSpring, animated } from '@react-spring/web';
import GhostButton from '../ui/GhostButton';
import { SPRING_SNAPPY } from '../../springs';
import { isHostBrowser } from '../../utils/pairToken';
import { ST_EXTENSION_HOST_ENABLED } from '../../utils/stExtensionHost';
import { useNarrowLayout } from '../../hooks/useNarrowLayout';

/** @typedef {'card' | 'chat' | 'st' | 'obsidian' | 'ext'} ImportPick */

const ITEMS = [
    { pick: 'card', label: 'Character card', hint: 'PNG or JSON' },
    { pick: 'chat', label: 'Chat export', hint: 'ST, C.ai, Janitor, Chub, Backyard' },
    { pick: 'st', label: 'SillyTavern folder', hint: 'Host PC only', hostOnly: true },
    ...(ST_EXTENSION_HOST_ENABLED
        ? [{ pick: 'ext', label: 'SillyTavern extension', hint: 'Folder or GitHub', hostOnly: true }]
        : []),
    { pick: 'obsidian', label: 'Obsidian vault', hint: 'Host PC only', hostOnly: true },
];

/**
 * Center-nav import menu. Creating new cards stays in Studio / Home empty states.
 */
export default function ImportMenu({ open, anchorRef, onClose, onPick }) {
    const wrapRef = useRef(null);
    const host = isHostBrowser();
    const narrow = useNarrowLayout();
    const visible = ITEMS.filter((row) => !row.hostOnly || (host && !narrow));

    const spring = useSpring({
        opacity: open ? 1 : 0,
        transform: open ? 'translateY(0px)' : 'translateY(-6px)',
        config: SPRING_SNAPPY,
    });

    useLayoutEffect(() => {
        if (!open || !anchorRef?.current || !wrapRef.current) return;
        const anchor = anchorRef.current;
        const wrap = wrapRef.current;
        const menu = wrap.firstElementChild;
        if (!menu) return;
        const r = anchor.getBoundingClientRect();
        const margin = 8;
        wrap.style.top = `${r.bottom + margin}px`;
        const menuRect = menu.getBoundingClientRect();
        const menuWidth = menuRect.width || 220;
        const menuHeight = menuRect.height || wrap.offsetHeight || 160;
        const pad = 12;
        const centeredLeft = r.left + r.width / 2 - menuWidth / 2;
        const clampedLeft = Math.max(pad, Math.min(centeredLeft, window.innerWidth - pad - menuWidth));
        wrap.style.left = `${Math.round(clampedLeft)}px`;
        const spaceBelow = window.innerHeight - r.bottom;
        if (spaceBelow < menuHeight + margin + pad) {
            wrap.style.top = `${Math.max(pad, r.top - menuHeight - margin)}px`;
        }
    }, [open, anchorRef]);

    useEffect(() => {
        if (!open) return undefined;
        const onDoc = (e) => {
            const t = e.target;
            if (wrapRef.current?.contains(t)) return;
            if (anchorRef?.current?.contains(t)) return;
            onClose();
        };
        const onKey = (e) => {
            if (e.key === 'Escape') onClose();
        };
        document.addEventListener('mousedown', onDoc);
        document.addEventListener('keydown', onKey);
        return () => {
            document.removeEventListener('mousedown', onDoc);
            document.removeEventListener('keydown', onKey);
        };
    }, [open, onClose, anchorRef]);

    return (
        <div
            ref={wrapRef}
            className="et-forge-menu-wrap"
            aria-hidden={!open}
            style={{
                pointerEvents: open ? 'auto' : 'none',
                visibility: open ? 'visible' : 'hidden',
            }}
        >
            <animated.div className="et-forge-menu" role="menu" aria-label="Import" style={spring}>
                <ul className="et-forge-menu__list">
                    {visible.map(({ pick, label, hint }) => (
                        <li key={pick} className="et-forge-menu__item">
                            <GhostButton
                                type="button"
                                role="menuitem"
                                className="et-forge-menu__btn"
                                onClick={() => onPick(pick)}
                            >
                                <span className="et-forge-menu__btn-label">{label}</span>
                                {hint ? <span className="et-forge-menu__btn-hint">{hint}</span> : null}
                            </GhostButton>
                        </li>
                    ))}
                </ul>
            </animated.div>
        </div>
    );
}
