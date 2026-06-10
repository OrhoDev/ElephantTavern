import { useLayoutEffect, useMemo, useRef, useState } from 'react';
import { animated, useSpring } from '@react-spring/web';
import GhostButton from '../../components/ui/GhostButton';
import { Icons } from '../../components/ui/Icons';
import { SPRING_SNAPPY } from '../../springs';

export default function TechniqueList({ techniques, onChange, suggestionChips, onAddSuggestion, onDismissSuggestion }) {
    const names = Object.keys(techniques || {});
    const [query, setQuery] = useState('');
    const [open, setOpen] = useState(() => new Set(names));
    const chipCount = suggestionChips?.length ?? 0;
    const filteredNames = useMemo(() => {
        const q = query.trim().toLowerCase();
        if (!q) return names;
        return names.filter((name) => String(name || '').toLowerCase().includes(q));
    }, [names, query]);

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
            <label className="et-studio-field">
                <span className="et-studio-field__l">Search techniques</span>
                <input
                    type="text"
                    className="et-studio-input"
                    value={query}
                    placeholder="Filter by technique name..."
                    onChange={(e) => setQuery(e.target.value)}
                />
            </label>

            {chipCount ? (
                <div className="et-studio-chips">
                    {suggestionChips.map((s, i) => (
                        <div key={`${s.name}-${i}`} className="et-studio-chip">
                            <span>{s.name}</span>
                            <GhostButton
                                type="button"
                                className="et-studio-chip__btn et-btn--icon"
                                onClick={() => onAddSuggestion(s)}
                                title="Add technique"
                                aria-label="Add technique"
                            >
                                <Icons.Plus className="et-studio-chip__icon" aria-hidden />
                            </GhostButton>
                            <GhostButton
                                type="button"
                                className="et-studio-chip__x et-btn--icon"
                                onClick={() => onDismissSuggestion(i)}
                                title="Dismiss"
                                aria-label="Dismiss suggestion"
                            >
                                <Icons.X className="et-studio-chip__icon" aria-hidden />
                            </GhostButton>
                        </div>
                    ))}
                </div>
            ) : null}

            <div className="et-studio-nav-scroll et-studio-nav-scroll--in-pane et-studio-nav-scroll--native-hide-bar">
                <ul className="et-studio-tech-list">
                    {filteredNames.map((name) => (
                        <TechniqueRow
                            key={name}
                            name={name}
                            ent={normEntry(techniques[name])}
                            isOpen={open.has(name)}
                            onToggle={() =>
                                setOpen((s) => {
                                    const n = new Set(s);
                                    if (n.has(name)) n.delete(name);
                                    else n.add(name);
                                    return n;
                                })
                            }
                            onRename={(newName) => renameTech(name, newName)}
                            onPatch={(patch) => setTech(name, patch)}
                            onRemove={() => removeTech(name)}
                        />
                    ))}
                    {filteredNames.length === 0 ? (
                        <li className="et-studio-muted">No techniques match this search.</li>
                    ) : null}
                </ul>
            </div>
            <GhostButton
                type="button"
                className="et-studio-btn et-studio-btn--ghost et-btn--icon"
                onClick={addBlank}
                title="Add technique"
                aria-label="Add technique"
            >
                <Icons.Plus className="et-studio-chip__icon" aria-hidden />
            </GhostButton>
        </section>
    );
}

function TechniqueRow({ name, ent, isOpen, onToggle, onRename, onPatch, onRemove }) {
    const innerRef = useRef(null);
    const [measured, setMeasured] = useState(0);

    useLayoutEffect(() => {
        if (!isOpen) {
            setMeasured(0);
            return;
        }
        const el = innerRef.current;
        if (el) setMeasured(el.scrollHeight);
    }, [isOpen, name, ent.description, ent.cost, ent.requirements]);

    const bodySpring = useSpring({
        maxHeight: isOpen ? measured : 0,
        opacity: isOpen ? 1 : 0,
        config: SPRING_SNAPPY,
    });

    const preview = (ent.description || '').split('\n')[0].slice(0, 72);

    return (
        <li className="et-studio-tech">
            <GhostButton type="button" className="et-studio-tech-head" onClick={onToggle}>
                <span className="et-studio-tech-name">{name}</span>
                <span className="et-studio-tech-preview">{preview || '—'}</span>
            </GhostButton>
            <animated.div className="et-studio-tech-body-wrap et-studio-tech-body-wrap--spring" style={bodySpring}>
                <div ref={innerRef} className="et-studio-tech-body">
                    <label className="et-studio-field">
                        <span className="et-studio-field__l">Name</span>
                        <input
                            type="text"
                            className="et-studio-input"
                            defaultValue={name}
                            onBlur={(e) => onRename(e.target.value)}
                        />
                    </label>
                    <label className="et-studio-field">
                        <span className="et-studio-field__l">Description</span>
                        <textarea
                            className="et-studio-textarea"
                            rows={3}
                            value={ent.description}
                            onChange={(e) => onPatch({ description: e.target.value })}
                        />
                    </label>
                    <label className="et-studio-field">
                        <span className="et-studio-field__l">Cost</span>
                        <input
                            type="text"
                            className="et-studio-input"
                            value={ent.cost}
                            onChange={(e) => onPatch({ cost: e.target.value })}
                        />
                    </label>
                    <label className="et-studio-field">
                        <span className="et-studio-field__l">Requirements</span>
                        <input
                            type="text"
                            className="et-studio-input"
                            value={ent.requirements}
                            onChange={(e) => onPatch({ requirements: e.target.value })}
                        />
                    </label>
                    <div className="et-studio-row-btns">
                        <GhostButton
                            type="button"
                            className="et-icon-action et-icon-action--remove"
                            onClick={onRemove}
                            title="Remove technique"
                            aria-label="Remove technique"
                        >
                            <Icons.Trash aria-hidden />
                        </GhostButton>
                    </div>
                </div>
            </animated.div>
        </li>
    );
}
