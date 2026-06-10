import { useEffect, useRef, useState } from 'react';
import GhostButton from '../../components/ui/GhostButton';
import { Icons } from '../../components/ui/Icons';

export default function StudioHeadMenu({ children, label = 'More options' }) {
    const [open, setOpen] = useState(false);
    const rootRef = useRef(null);

    useEffect(() => {
        if (!open) return undefined;
        const onDoc = (e) => {
            if (rootRef.current && !rootRef.current.contains(e.target)) setOpen(false);
        };
        document.addEventListener('mousedown', onDoc);
        return () => document.removeEventListener('mousedown', onDoc);
    }, [open]);

    return (
        <div className="et-studio-head-menu" ref={rootRef}>
            <GhostButton
                type="button"
                className="et-icon-action"
                onClick={() => setOpen((v) => !v)}
                title={label}
                aria-label={label}
                aria-expanded={open}
            >
                <Icons.MoreHorizontal aria-hidden />
            </GhostButton>
            {open ? (
                <div className="et-studio-head-menu__panel" role="menu">
                    {typeof children === 'function' ? children(() => setOpen(false)) : children}
                </div>
            ) : null}
        </div>
    );
}

export function StudioHeadMenuItem({ onClick, disabled, children }) {
    return (
        <button
            type="button"
            className="et-studio-head-menu__item"
            disabled={disabled}
            role="menuitem"
            onClick={onClick}
        >
            {children}
        </button>
    );
}
