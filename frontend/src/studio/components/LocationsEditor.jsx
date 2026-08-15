import { useEffect, useRef } from 'react';
import GhostButton from '../../components/ui/GhostButton';
import { EtRow, EtRowItem, EtRowList } from '../../components/ui/EtRow';
import { Icons } from '../../components/ui/Icons';

function emptyRow(clientId) {
    return { _clientId: clientId, id: '', name: '', parent: '', description: '' };
}

function rowKey(row, index) {
    return String(row?._clientId || row?.id || `loc-${index}`);
}

export default function LocationsEditor({ locations, onChange }) {
    const scrollRef = useRef(null);
    const lastCount = useRef(locations.length);
    const nextClientId = useRef(0);
    const parentNames = locations
        .map((row) => String(row.name || '').trim())
        .filter(Boolean);

    useEffect(() => {
        if (locations.length > lastCount.current && scrollRef.current) {
            scrollRef.current.scrollTo({
                top: scrollRef.current.scrollHeight,
                behavior: 'smooth',
            });
        }
        lastCount.current = locations.length;
    }, [locations.length]);

    const addRow = () => {
        nextClientId.current += 1;
        onChange([...(locations || []), emptyRow(`loc-${nextClientId.current}`)]);
    };
    const update = (i, field, value) => {
        const next = (locations || []).map((row, j) => (j === i ? { ...row, [field]: value } : row));
        onChange(next);
    };
    const remove = (i) => onChange((locations || []).filter((_, j) => j !== i));

    return (
        <section className="et-studio-section">
            <h3 className="et-studio-h3">Structured locations</h3>
            <p className="et-studio-muted et-studio-muted--tight">
                Named places with optional parent groupings (e.g. Kitchen inside an apartment).
                Parent is the site: occupancy treats sibling rooms as the same place, and
                someone placed in a child room counts as being at the parent. Synced to play
                memory for multi-room snapshots and phone-call context.
            </p>

            <div ref={scrollRef} className="et-studio-nav-scroll et-studio-nav-scroll--in-pane">
                <EtRowList>
                    {(locations || []).length === 0 ? (
                        <p className="et-studio-muted">No locations yet — add rooms, buildings, or regions.</p>
                    ) : null}
                    {(locations || []).map((row, i) => (
                        <EtRowItem key={rowKey(row, i)}>
                            <EtRow
                                actions={(
                                    <GhostButton
                                        type="button"
                                        className="et-icon-action et-icon-action--remove"
                                        onClick={() => remove(i)}
                                        title="Remove location"
                                        aria-label="Remove location"
                                    >
                                        <Icons.Trash aria-hidden />
                                    </GhostButton>
                                )}
                            >
                                <div className="et-loc-row">
                                    <label className="et-rel-field">
                                        <span className="et-rel-field__label">Name</span>
                                        <input
                                            type="text"
                                            className="et-studio-input et-studio-input--sm"
                                            value={row.name || ''}
                                            onChange={(e) => update(i, 'name', e.target.value)}
                                            placeholder="Kitchen"
                                        />
                                    </label>
                                    <label className="et-rel-field et-rel-field--grow">
                                        <span className="et-rel-field__label">Parent</span>
                                        <select
                                            className="et-studio-input et-studio-input--sm"
                                            value={row.parent || ''}
                                            onChange={(e) => update(i, 'parent', e.target.value)}
                                        >
                                            <option value="">— none —</option>
                                            {parentNames
                                                .filter((n) => n !== row.name)
                                                .map((n) => (
                                                    <option key={n} value={n}>
                                                        {n}
                                                    </option>
                                                ))}
                                        </select>
                                    </label>
                                    <label className="et-rel-backstory">
                                        <span className="et-rel-field__label">Description</span>
                                        <textarea
                                            className="et-studio-input et-studio-textarea"
                                            rows={2}
                                            value={row.description || ''}
                                            onChange={(e) => update(i, 'description', e.target.value)}
                                            placeholder="Short blurb for narrator reference…"
                                        />
                                    </label>
                                </div>
                            </EtRow>
                        </EtRowItem>
                    ))}
                </EtRowList>
            </div>

            <GhostButton type="button" className="et-studio-add-row" onClick={addRow}>
                <Icons.Plus className="et-studio-chip__icon" aria-hidden />
                Add location
            </GhostButton>
        </section>
    );
}
