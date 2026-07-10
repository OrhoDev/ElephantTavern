import { useEffect, useRef } from 'react';
import GhostButton from '../../components/ui/GhostButton';
import { EtRow, EtRowItem, EtRowList } from '../../components/ui/EtRow';
import { Icons } from '../../components/ui/Icons';

const COMMON_PREDICATES = [
    'friend', 'enemy', 'rival', 'sibling', 'parent', 'child',
    'lover', 'mentor', 'student', 'boss', 'employee', 'ally',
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
                behavior: 'smooth',
            });
        }
        lastCount.current = triples.length;
    }, [triples.length]);

    const addRow = () => onChange([...triples, { predicate: '', object: '', context: '' }]);
    const update = (i, field, v) => {
        const next = triples.map((r, j) => (j === i ? { ...r, [field]: v } : r));
        onChange(next);
    };
    const remove = (i) => onChange(triples.filter((_, j) => j !== i));

    return (
        <section className="et-studio-section">
            <h3 className="et-studio-h3">Relationships</h3>
            <p className="et-studio-muted et-studio-muted--tight">
                Subject: {subjectName || '-'}
            </p>
            <p className="et-studio-muted et-rel-hint">
                Role &amp; stance compile to play edges. Backstory is optional prose — injected in play only when both characters share a scene.
            </p>

            {suggestionChips?.length ? (
                <div className="et-studio-chips">
                    {suggestionChips.map((s, i) => (
                        <div key={`${s.predicate}-${s.object}-${i}`} className="et-studio-chip">
                            <span>
                                {s.object} → {s.predicate}
                            </span>
                            <GhostButton
                                type="button"
                                className="et-studio-chip__btn et-btn--icon"
                                onClick={() => onAddSuggestion(s)}
                                title="Add relationship"
                                aria-label="Add relationship"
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

            <div ref={scrollRef} className="et-studio-nav-scroll et-studio-nav-scroll--in-pane">
                <EtRowList>
                    {triples.map((row, i) => (
                        <EtRowItem key={i}>
                            <EtRow
                                className="et-row--relationship"
                                actions={(
                                    <GhostButton
                                        type="button"
                                        className="et-icon-action et-icon-action--remove"
                                        onClick={() => remove(i)}
                                        title="Remove relationship"
                                        aria-label="Remove relationship"
                                    >
                                        <Icons.Trash aria-hidden />
                                    </GhostButton>
                                )}
                            >
                                <div className="et-rel-row">
                                    <div className="et-rel-row__main">
                                        <span className="et-row__subject-label">{subjectName || '…'}</span>
                                        <div className="et-row__relation-line">
                                            <label className="et-rel-field">
                                                <span className="et-rel-field__label">Toward</span>
                                                <input
                                                    type="text"
                                                    className="et-studio-input et-studio-input--sm"
                                                    value={row.object}
                                                    onChange={(e) => update(i, 'object', e.target.value)}
                                                    list="studio-entity-names"
                                                    placeholder="Character name"
                                                />
                                            </label>
                                            <span className="et-row__relation-arrow" aria-hidden>→</span>
                                            <label className="et-rel-field et-rel-field--grow">
                                                <span className="et-rel-field__label">Role &amp; stance</span>
                                                <input
                                                    type="text"
                                                    className="et-studio-input et-studio-input--sm"
                                                    value={row.predicate}
                                                    onChange={(e) => update(i, 'predicate', e.target.value)}
                                                    list="studio-predicates"
                                                    placeholder="Bandmate (Sardonic solidarity)"
                                                />
                                            </label>
                                        </div>
                                    </div>
                                    <label className="et-rel-backstory">
                                        <span className="et-rel-field__label">Backstory (optional)</span>
                                        <textarea
                                            className="et-studio-input et-rel-backstory__input"
                                            rows={2}
                                            value={row.context || ''}
                                            onChange={(e) => update(i, 'context', e.target.value)}
                                            placeholder="Why they feel this way — e.g. Scott left for Toronto without telling her, and Kim masks hurt with sarcasm."
                                        />
                                    </label>
                                </div>
                            </EtRow>
                        </EtRowItem>
                    ))}
                </EtRowList>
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
            <GhostButton
                type="button"
                className="et-studio-add-rel-btn et-btn--ghost et-btn--block et-btn--icon"
                onClick={addRow}
                title="Add relationship"
                aria-label="Add relationship"
            >
                <Icons.Plus className="et-studio-chip__icon" aria-hidden />
            </GhostButton>
        </section>
    );
}
