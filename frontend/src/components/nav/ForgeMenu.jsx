import './forge.css';
import { useEffect, useLayoutEffect, useRef } from 'react';
import { useSpring, animated } from '@react-spring/web';
import GhostButton from '../ui/GhostButton';
import { SPRING_SNAPPY } from '../../springs';

const ITEMS = [
    { creationType: 'character', label: 'Character' },
    { creationType: 'persona', label: 'Persona' },
    { creationType: 'world', label: 'World' },
    { creationType: 'technique', label: 'Technique' },
    { creationType: 'track', label: 'Track' },
];

export default function ForgeMenu({ open, anchorRef, onClose, onPick }) {
    const wrapRef = useRef(null);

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
        const menuWidth = menuRect.width || 192;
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
        if (!open) return;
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
            <animated.div className="et-forge-menu" role="menu" aria-label="Forge quick menu" style={spring}>
                <ul className="et-forge-menu__list">
                    {ITEMS.map(({ creationType, label }) => (
                        <li key={creationType} className="et-forge-menu__item">
                            <GhostButton
                                type="button"
                                role="menuitem"
                                className="et-forge-menu__btn"
                                onClick={() => onPick(creationType)}
                            >
                                {label}
                            </GhostButton>
                        </li>
                    ))}
                </ul>
            </animated.div>
        </div>
    );
}
