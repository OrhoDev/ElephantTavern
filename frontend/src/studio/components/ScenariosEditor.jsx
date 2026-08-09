import { useEffect, useRef } from 'react';
import GhostButton from '../../components/ui/GhostButton';
import { EtRow, EtRowItem, EtRowList } from '../../components/ui/EtRow';
import { Icons } from '../../components/ui/Icons';

function emptyRow(clientId) {
    return { _clientId: clientId, title: '', scenario: '' };
}

function rowKey(row, index) {
    return String(row?._clientId || `scenario-${index}`);
}

export default function ScenariosEditor({ scenarios, onChange }) {
    const scrollRef = useRef(null);
    const lastCount = useRef(scenarios.length);
    const nextClientId = useRef(0);

    useEffect(() => {
        if (scenarios.length > lastCount.current && scrollRef.current) {
            scrollRef.current.scrollTo({
                top: scrollRef.current.scrollHeight,
                behavior: 'smooth',
            });
        }
        lastCount.current = scenarios.length;
    }, [scenarios.length]);

    const addRow = () => {
        nextClientId.current += 1;
        onChange([...(scenarios || []), emptyRow(`scenario-${nextClientId.current}`)]);
    };
    const update = (i, field, value) => {
        const next = (scenarios || []).map((row, j) => (j === i ? { ...row, [field]: value } : row));
        onChange(next);
    };
    const remove = (i) => onChange((scenarios || []).filter((_, j) => j !== i));

    return (
        <section className="et-studio-section">
            <h3 className="et-studio-h3">Starting scenarios</h3>
            <p className="et-studio-muted et-studio-muted--tight">
                Optional opening presets players can pick at session start — tone, stakes, and what
                is happening. Not a script. Leave empty for freeform openings.
            </p>

            <div ref={scrollRef} className="et-studio-nav-scroll et-studio-nav-scroll--in-pane">
                <EtRowList>
                    {(scenarios || []).length === 0 ? (
                        <p className="et-studio-muted">No scenarios yet — add domestic mornings, road trips, tense standoffs, etc.</p>
                    ) : null}
                    {(scenarios || []).map((row, i) => (
                        <EtRowItem key={rowKey(row, i)}>
                            <EtRow
                                actions={(
                                    <GhostButton
                                        type="button"
                                        className="et-icon-action et-icon-action--remove"
                                        onClick={() => remove(i)}
                                        title="Remove scenario"
                                        aria-label="Remove scenario"
                                    >
                                        <Icons.Trash aria-hidden />
                                    </GhostButton>
                                )}
                            >
                                <div className="et-scenario-row">
                                    <label className="et-rel-field">
                                        <span className="et-rel-field__label">Title</span>
                                        <input
                                            type="text"
                                            className="et-studio-input et-studio-input--sm"
                                            value={row.title || ''}
                                            onChange={(e) => update(i, 'title', e.target.value)}
                                            placeholder="Morning at home"
                                        />
                                    </label>
                                    <label className="et-rel-field et-rel-field--grow">
                                        <span className="et-rel-field__label">Opening guidance</span>
                                        <textarea
                                            className="et-studio-input et-studio-textarea et-studio-textarea--sm"
                                            rows={3}
                                            value={row.scenario || ''}
                                            onChange={(e) => update(i, 'scenario', e.target.value)}
                                            placeholder="Jack and Kim are packing to leave. The mood is domestic and low-key."
                                        />
                                    </label>
                                </div>
                            </EtRow>
                        </EtRowItem>
                    ))}
                </EtRowList>
            </div>

            <GhostButton type="button" className="et-studio-add-row" onClick={addRow}>
                + Add scenario
            </GhostButton>
        </section>
    );
}
