import { useState, useRef, useEffect, useMemo, useLayoutEffect, useCallback } from 'react';
import { createPortal } from 'react-dom';

function compareNames(a, b) {
    return String(a?.name || a?.id || '').localeCompare(String(b?.name || b?.id || ''), undefined, { sensitivity: 'base' });
}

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
    const maxHeight = Math.max(120, Math.min(300, preferUp ? spaceAbove : spaceBelow));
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

export default function EntityCombobox({ apiBase, endpoint, placeholder, onSelect, onCreatenew, upwards }) {
    const base = String(apiBase || '').replace(/\/$/, '');
    const [query, setQuery] = useState('');
    const [options, setOptions] = useState([]);
    const [loading, setLoading] = useState(false);
    const [open, setOpen] = useState(false);
    const [pos, setPos] = useState(null);
    const wrapRef = useRef(null);
    const listRef = useRef(null);

    useEffect(() => {
        if (!open) return undefined;
        let cancelled = false;
        const fetchOptions = async () => {
            setLoading(true);
            try {
                const r = await fetch(`${base}${endpoint}`);
                if (!cancelled && r.ok) setOptions(await r.json());
            } catch { /* */ }
            finally {
                if (!cancelled) setLoading(false);
            }
        };
        void fetchOptions();
        return () => { cancelled = true; };
    }, [base, endpoint, open]);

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

    const filtered = useMemo(() => {
        const q = query.trim().toLowerCase();
        return options
            .filter((o) => {
                if (!q) return true;
                return String(o.name || '').toLowerCase().includes(q)
                    || String(o.id || '').toLowerCase().includes(q);
            })
            .sort(compareNames);
    }, [options, query]);

    const preferUp = Boolean(pos?.preferUp);

    const menu = open
        ? createPortal(
            <ul
                ref={listRef}
                className={`et-combobox__list et-combobox__list--portal ${preferUp ? 'et-combobox__list--up' : ''}`.trim()}
                style={pos || { position: 'fixed', left: -9999, top: 0, visibility: 'hidden' }}
                role="listbox"
            >
                {filtered.map((o) => (
                    <li key={o.id}>
                        <button
                            type="button"
                            className="et-combobox__item"
                            onMouseDown={(e) => e.preventDefault()}
                            onClick={(e) => {
                                e.preventDefault();
                                e.stopPropagation();
                                onSelect(o);
                                setOpen(false);
                                setQuery('');
                            }}
                        >
                            {o.name}
                        </button>
                    </li>
                ))}
                {loading ? <li className="et-combobox__empty">Loading…</li> : null}
                {!loading && filtered.length === 0 ? (
                    <li className="et-combobox__empty">No matches found.</li>
                ) : null}
                {onCreatenew ? (
                    <li>
                        <button
                            type="button"
                            className="et-combobox__item et-combobox__item--create"
                            onMouseDown={(e) => e.preventDefault()}
                            onClick={(e) => {
                                e.preventDefault();
                                e.stopPropagation();
                                onCreatenew();
                                setOpen(false);
                                setQuery('');
                            }}
                        >
                            + Create new
                        </button>
                    </li>
                ) : null}
            </ul>,
            document.body,
        )
        : null;

    return (
        <div ref={wrapRef} className={`et-combobox ${open ? 'et-combobox--open' : ''}`}>
            <input
                type="text"
                className={`et-studio-input ${open ? 'et-studio-input--open' : ''} ${open && preferUp ? 'et-studio-input--open-up' : ''}`}
                placeholder={placeholder}
                value={query}
                onChange={(e) => { setQuery(e.target.value); setOpen(true); }}
                onFocus={() => setOpen(true)}
            />
            {menu}
        </div>
    );
}
