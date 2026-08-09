import { useState, useRef, useEffect, useMemo } from 'react';
import GhostButton from './GhostButton';

function compareLabels(a, b) {
    return String(a || '').localeCompare(String(b || ''), undefined, { sensitivity: 'base' });
}

/**
 * A custom select component that follows the studio's design system.
 * Replaces standard HTML <select> elements.
 */
export default function CustomSelect({ 
    value, 
    onChange, 
    options, 
    className = '', 
    placeholder = 'Select option...',
    upwards = false,
    disabled = false,
    searchable = false,
    sortOptions = false,
    searchPlaceholder = 'Search…',
    listMinWidth,
    listClassName = '',
}) {
    const [open, setOpen] = useState(false);
    const [query, setQuery] = useState('');
    const wrapRef = useRef(null);
    const searchRef = useRef(null);

    useEffect(() => {
        const onDoc = (e) => {
            if (wrapRef.current && !wrapRef.current.contains(e.target)) setOpen(false);
        };
        document.addEventListener('mousedown', onDoc);
        return () => document.removeEventListener('mousedown', onDoc);
    }, []);

    useEffect(() => {
        if (!open) {
            setQuery('');
            return;
        }
        if (searchable) {
            const t = window.setTimeout(() => searchRef.current?.focus(), 0);
            return () => window.clearTimeout(t);
        }
        return undefined;
    }, [open, searchable]);

    const selectedOption = options.find(o => o.value === value);

    const displayOptions = useMemo(() => {
        let list = [...(options || [])];
        if (sortOptions) {
            list.sort((a, b) => compareLabels(a.label, b.label));
        }
        const q = query.trim().toLowerCase();
        if (searchable && q) {
            list = list.filter((o) =>
                String(o.label || '').toLowerCase().includes(q)
                || String(o.hint || '').toLowerCase().includes(q)
                || String(o.value || '').toLowerCase().includes(q),
            );
        }
        return list;
    }, [options, sortOptions, searchable, query]);

    return (
        <div ref={wrapRef} className={`et-combobox ${open ? 'et-combobox--open' : ''} ${className}`}>
            <button
                type="button"
                className={`et-studio-input et-studio-input--select ${open ? 'et-studio-input--open' : ''} ${open && upwards ? 'et-studio-input--open-up' : ''} ${disabled ? 'is-disabled' : ''}`}
                onClick={() => { if (!disabled) setOpen(!open); }}
                disabled={disabled}
            >
                {selectedOption ? (
                    <span className="et-combobox__value">{selectedOption.label}</span>
                ) : (
                    <span className="et-combobox__placeholder">{placeholder}</span>
                )}
                <span className={`et-select-arrow ${open ? 'et-select-arrow--open' : ''}`}>▼</span>
            </button>

            {open && (
                <ul
                    className={`et-combobox__list ${upwards ? 'et-combobox__list--up' : ''} ${listClassName}`.trim()}
                    style={listMinWidth ? {
                        minWidth: listMinWidth,
                        width: 'max-content',
                        maxWidth: 'min(28rem, 92vw)',
                        right: 'auto',
                    } : undefined}
                >
                    {searchable ? (
                        <li className="et-combobox__search-wrap">
                            <input
                                ref={searchRef}
                                type="text"
                                className="et-studio-input et-combobox__search"
                                placeholder={searchPlaceholder}
                                value={query}
                                onChange={(e) => setQuery(e.target.value)}
                                onKeyDown={(e) => e.stopPropagation()}
                            />
                        </li>
                    ) : null}
                    {displayOptions.map(o => (
                        <li key={o.value}>
                            <GhostButton
                                type="button"
                                className={`et-combobox__item ${o.value === value ? 'active' : ''}`}
                                onClick={() => {
                                    onChange(o.value);
                                    setOpen(false);
                                }}
                            >
                                {o.hint ? (
                                    <span className="et-combobox__item-stack">
                                        <span className="et-combobox__item-label">{o.label}</span>
                                        <span className="et-combobox__item-hint">{o.hint}</span>
                                    </span>
                                ) : (
                                    o.label
                                )}
                            </GhostButton>
                        </li>
                    ))}
                    {searchable && displayOptions.length === 0 ? (
                        <li className="et-combobox__empty">No matches found.</li>
                    ) : null}
                </ul>
            )}
        </div>
    );
}
