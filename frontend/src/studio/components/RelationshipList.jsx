import { useEffect, useRef } from 'react';
import GhostButton from '../../components/ui/GhostButton';
import InteractiveItem from '../../components/ui/InteractiveItem';
import { Icons } from '../../components/ui/Icons';

const COMMON_PREDICATES = [
    'friend', 'enemy', 'rival', 'sibling', 'parent', 'child', 
    'lover', 'mentor', 'student', 'boss', 'employee', 'ally'
];

export default function RelationshipList({
    subjectName,
    triples,
    onChange,
    suggestionChips,
    onAddSuggestion,
    onDismissSuggestion,
    otherNames,
}) {
    const scrollRef = useRef(null);
    const lastCount = useRef(triples.length);

    useEffect(() => {
        if (triples.length > lastCount.current && scrollRef.current) {
            scrollRef.current.scrollTo({
                top: scrollRef.current.scrollHeight,
                behavior: 'smooth'
            });
        }
        lastCount.current = triples.length;
    }, [triples.length]);

    const addRow = () => onChange([...triples, { predicate: '', object: '' }]);
    const update = (i, field, v) => {
        const next = triples.map((r, j) => (j === i ? { ...r, [field]: v } : r));
        onChange(next);
    };
    const remove = (i) => onChange(triples.filter((_, j) => j !== i));

    return (
        <section className="et-studio-section">
            <h3 className="et-studio-h3">Relationships</h3>
            <p className="et-studio-muted et-studio-muted--tight">Subject: {subjectName || '—'}</p>

            {suggestionChips?.length ? (
                <div className="et-studio-chips">
                    {suggestionChips.map((s, i) => (
                        <div key={`${s.predicate}-${s.object}-${i}`} className="et-studio-chip">
                            <span>
                                {s.predicate} → {s.object}
                            </span>
                            <GhostButton type="button" className="et-studio-chip__btn" onClick={() => onAddSuggestion(s)} title="Add relationship">
                                <Icons.Plus className="w-3.5 h-3.5" />
                            </GhostButton>
                            <GhostButton type="button" className="et-studio-chip__x" onClick={() => onDismissSuggestion(i)} title="Dismiss">
                                <Icons.X className="w-3.5 h-3.5" />
                            </GhostButton>
                        </div>
                    ))}
                </div>
            ) : null}

            <div ref={scrollRef} className="et-studio-nav-scroll et-studio-nav-scroll--in-pane">
                <ul className="et-studio-rel-list">
                    {triples.map((row, i) => (
                        <li key={i} className="relationship-group">
                            <span className="relationship-subject-label">{subjectName || '…'}</span>
                            <div className="relationship-group-content">
                                <input
                                    type="text"
                                    className="et-studio-input et-studio-input--sm"
                                    value={row.predicate}
                                    onChange={(e) => update(i, 'predicate', e.target.value)}
                                    list="studio-predicates"
                                    placeholder="e.g. friend"
                                />
                                <span className="et-studio-muted">→</span>
                                <input
                                    type="text"
                                    className="et-studio-input et-studio-input--sm"
                                    value={row.object}
                                    onChange={(e) => update(i, 'object', e.target.value)}
                                    list="studio-entity-names"
                                    placeholder="Name"
                                />
                            </div>
                            <button
                                type="button"
                                className="relationship-remove-btn"
                                onClick={() => remove(i)}
                                title="Remove relationship"
                            >
                                <Icons.Trash className="w-3.5 h-3.5" />
                            </button>
                        </li>
                    ))}
                </ul>
            </div>
            <datalist id="studio-predicates">
                {COMMON_PREDICATES.map((p) => (
                    <option key={p} value={p} />
                ))}
            </datalist>
            <datalist id="studio-entity-names">
                {(otherNames || []).map((n) => (
                    <option key={n} value={n} />
                ))}
            </datalist>
            <button type="button" className="et-studio-add-rel-btn" onClick={addRow}>
                <Icons.Plus className="w-3 h-3 mr-1" /> Add relationship
            </button>
        </section>
    );
}
