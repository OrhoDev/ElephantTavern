import { useState, useRef, useEffect, useMemo, useLayoutEffect, useCallback } from 'react';
import { createPortal } from 'react-dom';
import { Icons } from './Icons';

function compareLabels(a, b) {
    return String(a || '').localeCompare(String(b || ''), undefined, { sensitivity: 'base' });
}

function menuPosition(triggerEl, { upwards = false, listMinWidth, listMaxHeight = 300 } = {}) {
    if (!triggerEl) return null;
    const r = triggerEl.getBoundingClientRect();
    const gap = 4;
    const vw = window.innerWidth;
    const vh = window.innerHeight;
    const minW = listMinWidth
        ? Math.max(r.width, typeof listMinWidth === 'number' ? listMinWidth : parseFloat(listMinWidth) || r.width)
        : r.width;
    const width = Math.min(Math.max(minW, r.width), Math.min(28 * 16, vw - 16));
    const spaceBelow = vh - r.bottom - gap;
    const spaceAbove = r.top - gap;
    const preferUp = upwards || (spaceBelow < 160 && spaceAbove > spaceBelow);
    const maxHeight = Math.max(120, Math.min(listMaxHeight, preferUp ? spaceAbove : spaceBelow));
    const left = Math.min(Math.max(8, r.left), Math.max(8, vw - width - 8));
    return {
        position: 'fixed',
        left,
        width,
        maxHeight,
        top: preferUp ? 'auto' : r.bottom + gap,
        bottom: preferUp ? vh - r.top + gap : 'auto',
        preferUp,
    };
}

/**
 * Studio/home select. List is portaled to document.body so overflow parents
 * cannot clip it. Click uses preventDefault so <label> wrappers do not
 * double-toggle open/close.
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
    listMaxHeight = 300,
    listClassName = '',
    'aria-label': ariaLabel,
}) {
    const [open, setOpen] = useState(false);
    const [query, setQuery] = useState('');
    const [pos, setPos] = useState(null);
    const wrapRef = useRef(null);
    const listRef = useRef(null);
    const searchRef = useRef(null);

    const reposition = useCallback(() => {
        const next = menuPosition(wrapRef.current, { upwards, listMinWidth, listMaxHeight });
        if (next) setPos(next);
    }, [upwards, listMinWidth, listMaxHeight]);

    useLayoutEffect(() => {
        if (!open) {
            setPos(null);
            return undefined;
        }
        reposition();
        const onReposition = () => reposition();
        window.addEventListener('resize', onReposition);
        // bubble only — capture scroll reposition was fighting open
        window.addEventListener('scroll', onReposition, true);
        return () => {
            window.removeEventListener('resize', onReposition);
            window.removeEventListener('scroll', onReposition, true);
        };
    }, [open, reposition]);

    useEffect(() => {
        if (!open) return undefined;
        const onDoc = (e) => {
            const t = e.target;
            if (wrapRef.current?.contains(t)) return;
            if (listRef.current?.contains(t)) return;
            setOpen(false);
        };
        // Listen after this gesture finishes so the opening click cannot close us.
        const id = window.setTimeout(() => {
            document.addEventListener('mousedown', onDoc);
        }, 0);
        return () => {
            window.clearTimeout(id);
            document.removeEventListener('mousedown', onDoc);
        };
    }, [open]);

    useEffect(() => {
        if (!open) {
            setQuery('');
            return undefined;
        }
        if (!searchable) return undefined;
        const t = window.setTimeout(() => searchRef.current?.focus(), 0);
        return () => window.clearTimeout(t);
    }, [open, searchable]);

    const selectedOption = (options || []).find((o) => o.value === value);

    const displayOptions = useMemo(() => {
        let list = [...(options || [])];
        if (sortOptions) {
            list.sort((a, b) => compareLabels(a.label, b.label));
        }
        const q = query.trim().toLowerCase();
        if (searchable && q) {
            list = list.filter(
                (o) =>
                    String(o.label || '').toLowerCase().includes(q)
                    || String(o.hint || '').toLowerCase().includes(q)
                    || String(o.value || '').toLowerCase().includes(q),
            );
        }
        return list;
    }, [options, sortOptions, searchable, query]);

    const preferUp = Boolean(pos?.preferUp);

    const toggle = (e) => {
        // Inside <label>, the browser synthesizes a second click on the control.
        // preventDefault stops that double-toggle (open → immediate close).
        e.preventDefault();
        e.stopPropagation();
        if (disabled) return;
        setOpen((v) => !v);
    };

    const pick = (e, nextValue) => {
        e.preventDefault();
        e.stopPropagation();
        onChange?.(nextValue);
        setOpen(false);
    };

    const menu = open
        ? createPortal(
            <ul
                ref={listRef}
                className={`et-combobox__list et-combobox__list--portal ${preferUp ? 'et-combobox__list--up' : ''} ${listClassName}`.trim()}
                style={pos || { position: 'fixed', left: -9999, top: 0, visibility: 'hidden' }}
                role="listbox"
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
                            onMouseDown={(e) => e.stopPropagation()}
                        />
                    </li>
                ) : null}
                {displayOptions.map((o) => (
                    <li key={String(o.value)}>
                        <button
                            type="button"
                            className={`et-combobox__item ${o.value === value ? 'active' : ''}`}
                            onClick={(e) => pick(e, o.value)}
                            onMouseDown={(e) => {
                                // Keep focus; avoid label / outside-close races.
                                e.preventDefault();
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
                        </button>
                    </li>
                ))}
                {!displayOptions.length ? (
                    <li className="et-combobox__empty">{searchable ? 'No matches' : 'No options'}</li>
                ) : null}
            </ul>,
            document.body,
        )
        : null;

    return (
        <div ref={wrapRef} className={`et-combobox ${open ? 'et-combobox--open' : ''} ${className}`}>
            <button
                type="button"
                className={`et-studio-input et-studio-input--select ${open ? 'et-studio-input--open' : ''} ${open && preferUp ? 'et-studio-input--open-up' : ''} ${disabled ? 'is-disabled' : ''}`}
                onClick={toggle}
                disabled={disabled}
                aria-expanded={open}
                aria-haspopup="listbox"
                aria-label={ariaLabel || undefined}
            >
                {selectedOption ? (
                    <span className="et-combobox__value">{selectedOption.label}</span>
                ) : (
                    <span className="et-combobox__placeholder">{placeholder}</span>
                )}
                <Icons.ChevronDown
                    className={`et-select-arrow ${open ? 'et-select-arrow--open' : ''}`}
                    aria-hidden
                />
            </button>
            {menu}
        </div>
    );
}
