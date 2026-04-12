export default function RelationshipList({
    subjectName,
    triples,
    onChange,
    suggestionChips,
    onAddSuggestion,
    onDismissSuggestion,
    otherNames,
}) {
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
                <ul className="et-studio-rel-list">
                    {triples.map((row, i) => (
                        <li key={i} className="et-studio-rel-row">
                        <span className="et-studio-rel-subj">{subjectName || '…'}</span>
                        <input
                            type="text"
                            className="et-studio-input et-studio-input--sm"
                            placeholder="predicate"
                            value={row.predicate}
                            onChange={(e) => update(i, 'predicate', e.target.value)}
                            list={`rel-pred-${i}`}
                        />
                        <input
                            type="text"
                            className="et-studio-input et-studio-input--sm"
                            placeholder="object"
                            value={row.object}
                            onChange={(e) => update(i, 'object', e.target.value)}
                            list="studio-entity-names"
                        />
                        <button type="button" className="et-studio-icon-btn" onClick={() => remove(i)} aria-label="Remove">
                            ×
                        </button>
                        </li>
                    ))}
                </ul>
            </div>
            <datalist id="studio-entity-names">
                {(otherNames || []).map((n) => (
                    <option key={n} value={n} />
                ))}
            </datalist>
            <button type="button" className="et-studio-btn et-studio-btn--ghost" onClick={addRow}>
                + Add relationship
            </button>
        </section>
    );
}
