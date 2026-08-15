import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react';
import { createPortal } from 'react-dom';

function menuPosition(triggerEl, { upwards = false } = {}) {
    if (!triggerEl) return null;
    const r = triggerEl.getBoundingClientRect();
    const gap = 4;
    const vw = window.innerWidth;
    const vh = window.innerHeight;
    const width = Math.min(Math.max(r.width, 12 * 16), Math.min(28 * 16, vw - 16));
    const spaceBelow = vh - r.bottom - gap;
    const spaceAbove = r.top - gap;
    const preferUp = upwards || (spaceBelow < 160 && spaceAbove > spaceBelow);
    const maxHeight = Math.max(120, Math.min(240, preferUp ? spaceAbove : spaceBelow));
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
 * Free-text input with et-combobox suggestion list (established autofill pattern).
 * Unlike EntityCombobox, the typed value is kept even if it is not in the list.
 */
export default function StudioSuggestInput({
    value = '',
    onChange,
    suggestions = [],
    placeholder = '',
    disabled = false,
    className = '',
    'aria-label': ariaLabel,
    upwards = false,
}) {
    const [open, setOpen] = useState(false);
    const [pos, setPos] = useState(null);
    const wrapRef = useRef(null);
    const listRef = useRef(null);

    const filtered = useMemo(() => {
        const q = String(value || '').trim().toLowerCase();
        const pool = (suggestions || [])
            .map((s) => String(s || '').trim())
            .filter(Boolean);
        const seen = new Set();
        const out = [];
        for (const item of pool) {
            const key = item.toLowerCase();
            if (seen.has(key)) continue;
            if (q && !key.includes(q)) continue;
            seen.add(key);
            out.push(item);
            if (out.length >= 12) break;
        }
        return out;
    }, [suggestions, value]);

    const reposition = useCallback(() => {
        const next = menuPosition(wrapRef.current, { upwards });
        if (next) setPos(next);
    }, [upwards]);

    useLayoutEffect(() => {
        if (!open) {
            setPos(null);
            return undefined;
        }
        reposition();
        const onReposition = () => reposition();
        window.addEventListener('resize', onReposition);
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
        const id = window.setTimeout(() => {
            document.addEventListener('mousedown', onDoc);
        }, 0);
        return () => {
            window.clearTimeout(id);
            document.removeEventListener('mousedown', onDoc);
        };
    }, [open]);

    const preferUp = Boolean(pos?.preferUp);
    const showList = open && filtered.length > 0;

    const menu = showList
        ? createPortal(
            <ul
                ref={listRef}
                className={`et-combobox__list et-combobox__list--portal ${preferUp ? 'et-combobox__list--up' : ''}`.trim()}
                style={pos || { position: 'fixed', left: -9999, top: 0, visibility: 'hidden' }}
                role="listbox"
            >
                {filtered.map((item) => (
                    <li key={item}>
                        <button
                            type="button"
                            className="et-combobox__item"
                            onMouseDown={(e) => e.preventDefault()}
                            onClick={(e) => {
                                e.preventDefault();
                                e.stopPropagation();
                                onChange?.(item);
                                setOpen(false);
                            }}
                        >
                            {item}
                        </button>
                    </li>
                ))}
            </ul>,
            document.body,
        )
        : null;

    return (
        <div
            ref={wrapRef}
            className={`et-combobox et-suggest ${open ? 'et-combobox--open' : ''} ${className}`.trim()}
        >
            <input
                type="text"
                className={`et-studio-input ${open ? 'et-studio-input--open' : ''} ${open && preferUp ? 'et-studio-input--open-up' : ''}`}
                value={value}
                disabled={disabled}
                placeholder={placeholder}
                aria-label={ariaLabel}
                aria-autocomplete="list"
                aria-expanded={showList}
                onChange={(e) => {
                    onChange?.(e.target.value);
                    setOpen(true);
                }}
                onFocus={() => setOpen(true)}
            />
            {menu}
        </div>
    );
}
