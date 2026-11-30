import { useEffect, useRef } from 'react';
import GhostButton from '../../components/ui/GhostButton';
import { EtRow, EtRowItem, EtRowList } from '../../components/ui/EtRow';
import { Icons } from '../../components/ui/Icons';
import StudioSuggestInput from './StudioSuggestInput';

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
    simple = false,
}) {
    const scrollRef = useRef(null);
    const scrollOnGrow = useRef(false);

    useEffect(() => {
        if (!scrollOnGrow.current || !scrollRef.current) {
            scrollOnGrow.current = false;
            return;
        }
        scrollOnGrow.current = false;
        scrollRef.current.scrollTo({
            top: scrollRef.current.scrollHeight,
            behavior: 'smooth',
        });
    }, [triples.length]);

    const addRow = () => {
        scrollOnGrow.current = true;
        onChange([...triples, { predicate: '', object: '', context: '' }]);
    };
    const update = (i, field, v) => {
        const next = triples.map((r, j) => (j === i ? { ...r, [field]: v } : r));
        onChange(next);
    };
    const remove = (i) => onChange(triples.filter((_, j) => j !== i));

    return (
        <section className="et-studio-section">
            <h3 className="et-studio-h3">
                <span className="et-studio-h3__text">Relationships</span>
                <span className="et-studio-field__mark">Optional</span>
            </h3>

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
                                onClick={() => {
                                    scrollOnGrow.current = true;
                                    onAddSuggestion(s);
                                }}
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
                            <EtRow className="et-row--relationship et-row--flush">
                                <div className="et-rel-row">
                                    <div className="et-rel-row__main">
                                        <span className="et-row__subject-label">{subjectName || '…'}</span>
                                        <div className="et-row__relation-line">
                                            <label className="et-rel-field">
                                                <span className="et-studio-field__l">Name</span>
                                                <StudioSuggestInput
                                                    value={row.object}
                                                    onChange={(next) => update(i, 'object', next)}
                                                    suggestions={otherNames || []}
                                                    placeholder="Kim"
                                                    aria-label="Relationship name"
                                                />
                                            </label>
                                            <span className="et-row__relation-arrow" aria-hidden>→</span>
                                            <label className="et-rel-field et-rel-field--grow">
                                                <span className="et-studio-field__l">Relation</span>
                                                <StudioSuggestInput
                                                    value={row.predicate}
                                                    onChange={(next) => update(i, 'predicate', next)}
                                                    suggestions={COMMON_PREDICATES}
                                                    placeholder="friend"
                                                    aria-label="Relationship type"
                                                />
                                            </label>
                                            <GhostButton
                                                type="button"
                                                className="et-icon-action et-icon-action--remove et-rel-remove"
                                                onClick={() => remove(i)}
                                                title="Remove relationship"
                                                aria-label="Remove relationship"
                                            >
                                                <Icons.Trash aria-hidden />
                                            </GhostButton>
                                        </div>
                                    </div>
                                    {simple ? null : (
                                    <label className="et-rel-backstory">
                                        <span className="et-studio-field__l">Note</span>
                                        <textarea
                                            className="et-studio-input et-rel-backstory__input"
                                            rows={2}
                                            value={row.context || ''}
                                            onChange={(e) => update(i, 'context', e.target.value)}
                                        />
                                    </label>
                                    )}
                                </div>
                            </EtRow>
                        </EtRowItem>
                    ))}
                </EtRowList>
            </div>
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
