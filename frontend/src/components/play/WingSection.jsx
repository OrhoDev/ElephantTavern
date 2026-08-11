import { useState } from 'react';
import { Icons } from '../ui/Icons';

/**
 * Compact collapsible block for Chat wing drawers.
 * Matches Studio panel-group tone without Studio chrome.
 */
export default function WingSection({
    title,
    defaultOpen = false,
    open: controlledOpen,
    onOpenChange,
    className = '',
    children,
}) {
    const [internalOpen, setInternalOpen] = useState(defaultOpen);
    const isControlled = controlledOpen !== undefined;
    const open = isControlled ? controlledOpen : internalOpen;

    const toggle = () => {
        const next = !open;
        if (onOpenChange) onOpenChange(next);
        else setInternalOpen(next);
    };

    return (
        <section
            className={[
                'wing-section',
                open ? 'wing-section--open' : 'wing-section--collapsed',
                className,
            ].filter(Boolean).join(' ')}
        >
            <button
                type="button"
                className="wing-section__head"
                onClick={toggle}
                aria-expanded={open}
            >
                <Icons.ChevronRight className="wing-section__chevron" aria-hidden />
                <span className="wing-section__title">{title}</span>
            </button>
            <div className="wing-section__body" hidden={!open} aria-hidden={!open}>
                {children}
            </div>
        </section>
    );
}
