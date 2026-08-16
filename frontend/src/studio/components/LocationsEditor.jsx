import { useRef } from 'react';
import GhostButton from '../../components/ui/GhostButton';
import { Icons } from '../../components/ui/Icons';
import StudioPanelGroup from './StudioPanelGroup';

function emptyRow(clientId) {
    return { _clientId: clientId, id: '', name: '', parent: '', description: '' };
}

function rowKey(row, index) {
    return String(row?._clientId || row?.id || `loc-${index}`);
}

export default function LocationsEditor({ locations, onChange }) {
    const nextClientId = useRef(0);
    const parentNames = locations
        .map((row) => String(row.name || '').trim())
        .filter(Boolean);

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
        <StudioPanelGroup
            title="Locations"
            hint="Named places. Parent is the site a room sits in."
            defaultOpen={false}
            trail={locations?.length ? String(locations.length) : null}
        >
            {(locations || []).length === 0 ? (
                <p className="et-studio-muted">None yet</p>
            ) : (
                <ul className="et-studio-stack">
                    {(locations || []).map((row, i) => (
                        <li key={rowKey(row, i)} className="et-studio-stack__item">
                            <div className="et-studio-stack__fields">
                                <div className="et-studio-stack__pair">
                                    <label className="et-studio-field">
                                        <span className="et-studio-field__l">Name</span>
                                        <input
                                            type="text"
                                            className="et-studio-input"
                                            value={row.name || ''}
                                            onChange={(e) => update(i, 'name', e.target.value)}
                                            placeholder="Kitchen"
                                        />
                                    </label>
                                    <label className="et-studio-field">
                                        <span className="et-studio-field__l" title="Place this sits inside. Empty if this is the site.">Parent</span>
                                        <select
                                            className="et-studio-input"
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
                                </div>
                                <label className="et-studio-field">
                                    <span className="et-studio-field__l">Description</span>
                                    <textarea
                                        className="et-studio-textarea"
                                        rows={2}
                                        value={row.description || ''}
                                        onChange={(e) => update(i, 'description', e.target.value)}
                                        placeholder="A cramped galley with a window on the alley."
                                    />
                                </label>
                            </div>
                            <GhostButton
                                type="button"
                                className="et-icon-action et-icon-action--remove"
                                onClick={() => remove(i)}
                                title="Remove location"
                                aria-label="Remove location"
                            >
                                <Icons.Trash aria-hidden />
                            </GhostButton>
                        </li>
                    ))}
                </ul>
            )}

            <GhostButton type="button" className="et-studio-btn et-studio-btn--sm" onClick={addRow}>
                <Icons.Plus className="et-studio-chip__icon" aria-hidden />
                Add location
            </GhostButton>
        </StudioPanelGroup>
    );
}
