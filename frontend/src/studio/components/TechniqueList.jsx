import { useState } from 'react';

export default function TechniqueList({ techniques, onChange, suggestionChips, onAddSuggestion, onDismissSuggestion }) {
    const names = Object.keys(techniques || {});
    const [open, setOpen] = useState(() => new Set(names));

    const normEntry = (v) => {
        if (typeof v === 'string') return { description: v, cost: '', requirements: '' };
        if (v && typeof v === 'object') {
            return {
                description: String(v.description ?? ''),
                cost: String(v.cost ?? ''),
                requirements: String(v.requirements ?? ''),
            };
        }
        return { description: '', cost: '', requirements: '' };
    };

    const setTech = (name, patch) => {
        const cur = normEntry(techniques[name]);
        onChange({ ...techniques, [name]: { ...cur, ...patch } });
    };

    const removeTech = (name) => {
        const next = { ...techniques };
        delete next[name];
        onChange(next);
        setOpen((s) => {
            const n = new Set(s);
            n.delete(name);
            return n;
        });
    };

    const addBlank = () => {
        let n = 'New technique';
        let i = 0;
        while (techniques[n]) {
            i += 1;
            n = `New technique ${i}`;
        }
        onChange({ ...techniques, [n]: { description: '', cost: '', requirements: '' } });
        setOpen((s) => new Set(s).add(n));
    };

    const renameTech = (oldName, newName) => {
        if (!newName.trim() || newName === oldName) return;
        const next = { ...techniques };
        next[newName.trim()] = next[oldName];
        delete next[oldName];
        onChange(next);
        setOpen((s) => {
            const n = new Set(s);
            n.delete(oldName);
            n.add(newName.trim());
            return n;
        });
    };

    return (
        <section className="et-studio-section">
            <h3 className="et-studio-h3">Techniques</h3>

            {suggestionChips?.length ? (
                <div className="et-studio-chips">
                    {suggestionChips.map((s, i) => (
                        <div key={`${s.name}-${i}`} className="et-studio-chip">
                            <span>{s.name}</span>
                            <button type="button" className="et-studio-chip__btn" onClick={() => onAddSuggestion(s)}>
                                Add
                            </button>
                            <button type="button" className="et-studio-chip__x" onClick={() => onDismissSuggestion(i)}>
                                ×
                            </button>
                        </div>
                    ))}
                </div>
            ) : null}

            <div className="et-studio-nav-scroll et-studio-nav-scroll--in-pane">
                <ul className="et-studio-tech-list">
                    {names.map((name) => {
                    const ent = normEntry(techniques[name]);
                    const isOpen = open.has(name);
                    const preview = (ent.description || '').split('\n')[0].slice(0, 72);
                    return (
                        <li key={name} className="et-studio-tech">
                            <button
                                type="button"
                                className="et-studio-tech-head"
                                onClick={() =>
                                    setOpen((s) => {
                                        const n = new Set(s);
                                        if (n.has(name)) n.delete(name);
                                        else n.add(name);
                                        return n;
                                    })
                                }
                            >
                                <span className="et-studio-tech-name">{name}</span>
                                <span className="et-studio-tech-preview">{preview || '—'}</span>
                            </button>
                            {isOpen ? (
                                <div className="et-studio-tech-body">
                                    <label className="et-studio-field">
                                        <span className="et-studio-field__l">Name</span>
                                        <input
                                            type="text"
                                            className="et-studio-input"
                                            defaultValue={name}
                                            onBlur={(e) => renameTech(name, e.target.value)}
                                        />
                                    </label>
                                    <label className="et-studio-field">
                                        <span className="et-studio-field__l">Description</span>
                                        <textarea
                                            className="et-studio-textarea"
                                            rows={3}
                                            value={ent.description}
                                            onChange={(e) => setTech(name, { description: e.target.value })}
                                        />
                                    </label>
                                    <label className="et-studio-field">
                                        <span className="et-studio-field__l">Cost</span>
                                        <input
                                            type="text"
                                            className="et-studio-input"
                                            value={ent.cost}
                                            onChange={(e) => setTech(name, { cost: e.target.value })}
                                        />
                                    </label>
                                    <label className="et-studio-field">
                                        <span className="et-studio-field__l">Requirements</span>
                                        <input
                                            type="text"
                                            className="et-studio-input"
                                            value={ent.requirements}
                                            onChange={(e) => setTech(name, { requirements: e.target.value })}
                                        />
                                    </label>
                                    <div className="et-studio-row-btns">
                                        <button type="button" className="et-studio-btn et-studio-btn--danger" onClick={() => removeTech(name)}>
                                            Delete
                                        </button>
                                    </div>
                                </div>
                            ) : null}
                        </li>
                    );
                    })}
                </ul>
            </div>
            <button type="button" className="et-studio-btn et-studio-btn--ghost" onClick={addBlank}>
                + Add technique
            </button>
        </section>
    );
}
