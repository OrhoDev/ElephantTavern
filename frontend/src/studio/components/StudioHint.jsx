import { useEffect, useRef, useState } from 'react';

/**
 * Small ? control for abstract Studio titles. Hover or click shows a short note.
 * Rendered as a span so it can sit beside a panel-group toggle without nested buttons.
 */
export default function StudioHint({ text }) {
    const [open, setOpen] = useState(false);
    const rootRef = useRef(null);
    const label = String(text || '').trim();

    useEffect(() => {
        if (!open || !label) return undefined;
        const onPointer = (e) => {
            if (!rootRef.current?.contains(e.target)) setOpen(false);
        };
        const onKey = (e) => {
            if (e.key === 'Escape') setOpen(false);
        };
        document.addEventListener('pointerdown', onPointer);
        document.addEventListener('keydown', onKey);
        return () => {
            document.removeEventListener('pointerdown', onPointer);
            document.removeEventListener('keydown', onKey);
        };
    }, [open, label]);

    if (!label) return null;

    const toggle = (e) => {
        e.preventDefault();
        e.stopPropagation();
        setOpen((v) => !v);
    };

    return (
        <span
            ref={rootRef}
            className={`et-studio-hint${open ? ' is-open' : ''}`}
            onClick={(e) => e.stopPropagation()}
            onPointerDown={(e) => e.stopPropagation()}
        >
            <span
                className="et-studio-hint__btn"
                role="button"
                tabIndex={0}
                aria-label={label}
                aria-expanded={open}
                onClick={toggle}
                onKeyDown={(e) => {
                    if (e.key === 'Enter' || e.key === ' ') toggle(e);
                }}
            >
                ?
            </span>
            <span className="et-studio-hint__pop" role="tooltip">
                {label}
            </span>
        </span>
    );
}

export function StudioSectionTitle({ children, hint, mark = '', className = '' }) {
    return (
        <h3 className={['et-studio-h3', className].filter(Boolean).join(' ')}>
            <span className="et-studio-h3__text">{children}</span>
            {mark ? <span className="et-studio-field__mark">{mark}</span> : null}
            {hint ? <StudioHint text={hint} /> : null}
        </h3>
    );
}

export function FieldLabel({ children, required = false }) {
    return (
        <span className="et-studio-field__l">
            {children}
            <span className="et-studio-field__mark">{required ? 'Required' : 'Optional'}</span>
        </span>
    );
}
