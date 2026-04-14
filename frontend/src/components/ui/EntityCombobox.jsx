import { useState, useRef, useEffect } from 'react';
import GhostButton from './GhostButton';

export default function EntityCombobox({ apiBase, endpoint, placeholder, onSelect, onCreatenew }) {
    const base = apiBase.replace(/\/$/, '');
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

    const filtered = options.filter(o => o.name.toLowerCase().includes(query.toLowerCase()));

    return (
        <div ref={wrapRef} className="et-combobox">
            <input
                type="text"
                className="et-studio-input"
                placeholder={placeholder}
                value={query}
                onChange={(e) => { setQuery(e.target.value); setOpen(true); }}
                onFocus={() => setOpen(true)}
            />
            {open && (
                <ul className="et-combobox__list">
                    {filtered.map(o => (
                        <li key={o.id}>
                            <button
                                type="button"
                                className="et-combobox__item"
                                onClick={() => { onSelect(o); setOpen(false); setQuery(''); }}
                            >
                                {o.name}
                            </button>
                        </li>
                    ))}
                    {filtered.length === 0 && <li className="et-combobox__empty">No matches found.</li>}
                    {onCreatenew && (
                        <li>
                            <button
                                type="button"
                                className="et-combobox__item et-combobox__item--create"
                                onClick={() => { onCreatenew(); setOpen(false); setQuery(''); }}
                            >
                                + Create new
                            </button>
                        </li>
                    )}
                </ul>
            )}
        </div>
    );
}
