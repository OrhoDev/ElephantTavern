import { useRef, useState } from 'react';
import CustomSelect from '../../components/ui/CustomSelect';
import GhostButton from '../../components/ui/GhostButton';
import { Icons } from '../../components/ui/Icons';
import { JsonToggleButton, JsonEditorPane } from './JsonPasteImport';
import StudioPanelGroup from './StudioPanelGroup';
import { useDebouncedEffect } from '../utils/useDebouncedEffect';
import { jsonEditorValue, WORLD_JSON_EXAMPLES } from '../utils/_worldImport';

function emptyRow(clientId) {
    return { _clientId: clientId, id: '', name: '', parent: '', description: '' };
}

function rowKey(row, index) {
    return String(row?._clientId || row?.id || `loc-${index}`);
}

function locationsForJson(rows) {
    return (rows || [])
        .map((row) => ({
            id: String(row?.id || '').trim(),
            name: String(row?.name || '').trim(),
            parent: String(row?.parent || '').trim(),
            description: String(row?.description || '').trim(),
        }))
        .filter((row) => row.name);
}

export function normalizeLocationFormRows(parsed) {
    let list = [];
    if (Array.isArray(parsed)) {
        list = parsed;
    } else if (parsed && typeof parsed === 'object') {
        if (Array.isArray(parsed.locations)) list = parsed.locations;
        else {
            list = Object.entries(parsed).map(([key, val]) => {
                if (val && typeof val === 'object' && !Array.isArray(val)) {
                    return { id: val.id || key, ...val };
                }
                return null;
            }).filter(Boolean);
        }
    } else {
        throw new Error('Expected a JSON array of locations');
    }
    return list.map((row, i) => ({
        _clientId: row?._clientId || row?.id || `loc-${i}`,
        id: String(row?.id || '').trim(),
        name: String(row?.name || '').trim(),
        parent: String(row?.parent || '').trim(),
        description: String(row?.description || '').trim(),
    }));
}

export default function LocationsEditor({ locations, onChange }) {
    const nextClientId = useRef(0);
    const [jsonMode, setJsonMode] = useState(false);
    const [jsonText, setJsonText] = useState('');
    const [jsonErr, setJsonErr] = useState('');
    const parentNames = (locations || [])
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

    const toggleJson = () => {
        if (jsonMode) {
            setJsonMode(false);
            return;
        }
        setJsonText(jsonEditorValue(locationsForJson(locations)));
        setJsonErr('');
        setJsonMode(true);
    };

    useDebouncedEffect(() => {
        if (!jsonMode || !jsonText.trim()) return;
        try {
            onChange(normalizeLocationFormRows(JSON.parse(jsonText)));
            setJsonErr('');
        } catch (e) {
            setJsonErr(e?.message || 'Invalid JSON');
        }
    }, [jsonMode, jsonText, onChange], 700);

    return (
        <StudioPanelGroup
            title="Locations"
            hint="Places and parent sites."
            defaultOpen={false}
            trail={locations?.length ? String(locations.length) : null}
            actions={<JsonToggleButton active={jsonMode} onClick={toggleJson} title="Edit locations.json" />}
        >
            {jsonMode ? (
                <JsonEditorPane
                    value={jsonText}
                    onChange={(e) => { setJsonText(e.target.value); setJsonErr(''); }}
                    error={jsonErr}
                    placeholder={WORLD_JSON_EXAMPLES.locations}
                    rows={16}
                />
            ) : (
                <>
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
                                            <div className="et-studio-field">
                                                <span className="et-studio-field__l" title="Place this sits inside. Empty if this is the site.">Parent</span>
                                                <CustomSelect
                                                    value={String(row.parent || '')}
                                                    onChange={(next) => update(i, 'parent', next)}
                                                    options={[
                                                        { value: '', label: 'None' },
                                                        ...parentNames
                                                            .filter((n) => n !== row.name)
                                                            .map((n) => ({ value: n, label: n })),
                                                    ]}
                                                    placeholder="None"
                                                    searchable={parentNames.length > 8}
                                                    sortOptions
                                                    searchPlaceholder="Search places…"
                                                    aria-label="Parent location"
                                                />
                                            </div>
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
                </>
            )}
        </StudioPanelGroup>
    );
}
