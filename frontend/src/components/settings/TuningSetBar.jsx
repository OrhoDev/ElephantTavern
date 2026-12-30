import { useEffect, useRef, useState } from 'react';
import CustomSelect from '../ui/CustomSelect';
import GhostButton from '../ui/GhostButton';
import PrimaryButton from '../ui/PrimaryButton';

/** Picks the tuning set to edit, and says where it is used. `act(body)` posts one change. */
export default function TuningSetBar({ apiBase, data, onPick, act, onSave, onLoad }) {
    const [naming, setNaming] = useState(null); // 'create' or 'rename'
    const [name, setName] = useState('');
    const [sure, setSure] = useState('');
    const [worlds, setWorlds] = useState([]);
    const fileRef = useRef(null);
    const current = data.sets.find((row) => row.id === data.set) || data.sets[0];

    useEffect(() => {
        let live = true;
        fetch(`${apiBase}/api/worlds`).then((r) => r.json()).then((body) => {
            if (!live) return;
            const rows = Array.isArray(body?.entries) && body.entries.length ? body.entries : (body?.worlds || []);
            setWorlds(rows
                .map((row) => (typeof row === 'string' ? { id: row, label: row } : { id: row.id, label: row.display_name || row.id }))
                // The library is a shelf for people and things, nobody plays in it.
                .filter((row) => row.id && row.id !== 'standalone'));
        }).catch(() => {});
        return () => { live = false; };
    }, [apiBase]);
    useEffect(() => { setSure(''); setNaming(null); }, [data.set]);

    const places = [{ id: 'talk', label: 'All Talk chats' }, ...worlds];
    const label = (id) => places.find((row) => row.id === id)?.label || id;
    const used = Object.entries(data.worlds).filter(([, set]) => set === data.set).map(([world]) => world);

    const submitName = () => {
        const body = naming === 'create' ? { action: 'create', name, copy_of: data.set } : { action: 'rename', set: data.set, name };
        void act(body).then((ok) => { if (ok) setNaming(null); });
    };
    const twice = (what, body, text) => (
        <GhostButton
            type="button"
            className="et-btn--sm"
            onClick={() => {
                if (sure !== what) setSure(what);
                else { setSure(''); void act(body); }
            }}
            onBlur={() => setSure('')}
        >
            {sure === what ? 'Click again to be sure' : text}
        </GhostButton>
    );

    return (
        <div className="et-tuning-bar">
            <div className="et-tuning-bar__row">
                <label className="et-tuning-bar__pick">
                    <span>Tuning set</span>
                    <CustomSelect value={data.set} onChange={onPick} options={data.sets.map((row) => ({ value: row.id, label: row.name }))} />
                </label>
                <GhostButton type="button" className="et-btn--sm" onClick={() => { setName(''); setNaming('create'); }}>New from this</GhostButton>
                {data.set ? (
                    <>
                        <GhostButton type="button" className="et-btn--sm" onClick={() => { setName(current.name); setNaming('rename'); }}>Rename</GhostButton>
                        {twice('delete', { action: 'delete', set: data.set }, 'Delete')}
                    </>
                ) : twice('clear', { action: 'clear', set: '' }, 'Reset all')}
                <GhostButton type="button" className="et-btn--sm" onClick={onSave}>Save as file</GhostButton>
                <GhostButton type="button" className="et-btn--sm" onClick={() => fileRef.current?.click()}>Load file</GhostButton>
                <input
                    ref={fileRef}
                    type="file"
                    accept=".json,application/json"
                    hidden
                    onChange={(e) => { const file = e.target.files?.[0]; e.target.value = ''; if (file) void onLoad(file); }}
                />
            </div>
            {naming ? (
                <form className="et-tuning-bar__row" onSubmit={(e) => { e.preventDefault(); submitName(); }}>
                    <input className="et-ms-input" autoFocus value={name} maxLength={60} aria-label="Name of the set" placeholder="Name, such as Slow burn" onChange={(e) => setName(e.target.value)} />
                    <PrimaryButton type="submit" className="et-btn--sm" disabled={!name.trim()}>{naming === 'create' ? 'Make it' : 'Rename'}</PrimaryButton>
                    <GhostButton type="button" className="et-btn--sm" onClick={() => setNaming(null)}>Cancel</GhostButton>
                </form>
            ) : null}
            {data.set ? (
                <div className="et-tuning-bar__row">
                    <span>{used.length ? 'Used in' : 'Not used anywhere yet.'}</span>
                    {used.map((world) => (
                        <GhostButton key={world} type="button" className="et-btn--sm" title={`Stop using it in ${label(world)}`} onClick={() => void act({ action: 'use', world, set: '' })}>
                            {label(world)} ×
                        </GhostButton>
                    ))}
                    <CustomSelect
                        value=""
                        placeholder="Use it in…"
                        onChange={(world) => { if (world) void act({ action: 'use', world, set: data.set }); }}
                        options={places.filter((row) => !used.includes(row.id)).map((row) => ({ value: row.id, label: row.label }))}
                    />
                </div>
            ) : <p className="et-tuning-bar__note">Main is used everywhere, except where another set is chosen.</p>}
        </div>
    );
}
