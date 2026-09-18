import { createContext, useContext, useEffect, useMemo, useState } from 'react';
import { Icons } from '../ui/Icons';

const WingAccordionContext = createContext(null);

/** Exclusive open: opening one WingSection closes the others in this group. */
export function WingAccordion({ defaultOpenId = null, children }) {
    const [openId, setOpenId] = useState(defaultOpenId);
    const value = useMemo(() => ({ openId, setOpenId }), [openId]);
    return (
        <WingAccordionContext.Provider value={value}>
            {children}
        </WingAccordionContext.Provider>
    );
}

/**
 * Compact collapsible block for Chat wing drawers.
 * Matches Studio panel-group tone without Studio chrome.
 * Pass `id` inside a WingAccordion for one-open-at-a-time behaviour.
 */
export default function WingSection({
    id = null,
    title,
    defaultOpen = false,
    open: controlledOpen,
    onOpenChange,
    className = '',
    children,
}) {
    const accordion = useContext(WingAccordionContext);
    const inAccordion = Boolean(accordion && id != null);
    const [internalOpen, setInternalOpen] = useState(defaultOpen);
    const isControlled = controlledOpen !== undefined;

    useEffect(() => {
        if (!inAccordion || !defaultOpen) return;
        accordion.setOpenId((cur) => (cur == null ? id : cur));
    }, [inAccordion, defaultOpen, id, accordion]);

    let open;
    if (isControlled) open = controlledOpen;
    else if (inAccordion) open = accordion.openId === id;
    else open = internalOpen;

    const toggle = () => {
        const next = !open;
        if (inAccordion) {
            accordion.setOpenId(next ? id : null);
        }
        if (onOpenChange) onOpenChange(next);
        else if (!isControlled && !inAccordion) setInternalOpen(next);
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
            <div
                className="wing-section__body"
                aria-hidden={!open}
                inert={!open ? true : undefined}
            >
                <div className="wing-section__clip">
                    <div className="wing-section__panel">
                        {children}
                    </div>
                </div>
            </div>
        </section>
    );
}
