import { useState, useRef, useEffect, useMemo } from 'react';
import GhostButton from './GhostButton';

function compareNames(a, b) {
    return String(a?.name || a?.id || '').localeCompare(String(b?.name || b?.id || ''), undefined, { sensitivity: 'base' });
}

export default function EntityCombobox({ apiBase, endpoint, placeholder, onSelect, onCreatenew, upwards }) {
    const base = String(apiBase || '').replace(/\/$/, '');
    const [query, setQuery] = useState('');
    const [options, setOptions] = useState([]);
    const [open, setOpen] = useState(false);
    const wrapRef = useRef(null);

    useEffect(() => {
        if (!open) return;
        const fetchOptions = async () => {
            try {
                const r = await fetch(`${base}${endpoint}`);
                if (r.ok) setOptions(await r.json());
            } catch { /* */ }
        };
        fetchOptions();
    }, [base, endpoint, open]);

    useEffect(() => {
        const onDoc = (e) => {
            if (wrapRef.current && !wrapRef.current.contains(e.target)) setOpen(false);
        };
        document.addEventListener('mousedown', onDoc);
        return () => document.removeEventListener('mousedown', onDoc);
    }, []);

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

    return (
        <div ref={wrapRef} className="et-combobox">
            <input
                type="text"
                className={`et-studio-input ${open ? 'et-studio-input--open' : ''} ${open && upwards ? 'et-studio-input--open-up' : ''}`}
                placeholder={placeholder}
                value={query}
                onChange={(e) => { setQuery(e.target.value); setOpen(true); }}
                onFocus={() => setOpen(true)}
            />
            {open && (
                <ul className={`et-combobox__list ${upwards ? 'et-combobox__list--up' : ''}`}>
                    {filtered.map(o => (
                        <li key={o.id}>
                            <GhostButton
                                type="button"
                                className="et-combobox__item"
                                onClick={() => { onSelect(o); setOpen(false); setQuery(''); }}
                            >
                                {o.name}
                            </GhostButton>
                        </li>
                    ))}
                    {filtered.length === 0 && <li className="et-combobox__empty">No matches found.</li>}
                    {onCreatenew && (
                        <li>
                            <GhostButton
                                type="button"
                                className="et-combobox__item et-combobox__item--create"
                                onClick={() => { onCreatenew(); setOpen(false); setQuery(''); }}
                            >
                                + Create new
                            </GhostButton>
                        </li>
                    )}
                </ul>
            )}
        </div>
    );
}
