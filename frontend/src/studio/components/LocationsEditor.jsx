import { useRef, useState } from 'react';
import CustomSelect from '../../components/ui/CustomSelect';
import GhostButton from '../../components/ui/GhostButton';
import { Icons } from '../../components/ui/Icons';
import { JsonToggleButton, JsonEditorPane } from './JsonPasteImport';
import StudioPanelGroup from './StudioPanelGroup';
import StudioSuggestInput from './StudioSuggestInput';
import { useDebouncedEffect } from '../utils/useDebouncedEffect';
import { jsonEditorValue, WORLD_JSON_EXAMPLES } from '../utils/_worldImport';

const DETAIL_FIELDS = [
    ['house_rules', 'House rules', 'Weapons stay with the doorman.'],
    ['after_dark', 'After dark', 'The stalls close and the dog fights start.'],
    ['leads_to', 'Ways out, one per line', 'Ember Market: ten minutes down the ramp'],
];

function emptyRow(clientId) {
    return {
        _clientId: clientId, id: '', name: '', parent: '', description: '',
        held_by: '', house_rules: '', after_dark: '', leads_to: '',
    };
}

/** Ways out are edited as lines: ``Place: how you get there``. */
function waysToText(raw) {
    if (!Array.isArray(raw)) return String(raw || '');
    return raw.map((way) => (
        way && typeof way === 'object' ? [way.to || way.name, way.how].filter(Boolean).join(': ') : String(way || '')
    )).filter(Boolean).join('\n');
}

function textToWays(text) {
    return String(text || '').split('\n').map((line) => {
        const [to, ...how] = line.split(':');
        const way = { to: to.trim() };
        if (how.join(':').trim()) way.how = how.join(':').trim();
        return way;
    }).filter((way) => way.to);
}

function rowKey(row, index) {
    return String(row?._clientId || row?.id || `loc-${index}`);
}

function locationForest(locations) {
    const rows = locations || [];
    const nameToIndex = new Map();
    rows.forEach((row, index) => {
        const name = String(row?.name || '').trim();
        if (name && !nameToIndex.has(name)) nameToIndex.set(name, index);
    });
    const parentOf = rows.map((row) => {
        const parent = String(row?.parent || '').trim();
        if (!parent) return -1;
        const parentIndex = nameToIndex.get(parent);
        return parentIndex == null ? -1 : parentIndex;
    });
    const inCycle = (index) => {
        const seen = new Set();
        let cursor = index;
        while (parentOf[cursor] >= 0) {
            if (seen.has(cursor)) return true;
            seen.add(cursor);
            cursor = parentOf[cursor];
        }
        return false;
    };
    const children = new Map();
    const roots = [];
    rows.forEach((_, index) => {
        const parentIndex = parentOf[index];
        if (parentIndex < 0 || parentIndex === index || inCycle(index)) {
            roots.push(index);
            return;
        }
        if (!children.has(parentIndex)) children.set(parentIndex, []);
        children.get(parentIndex).push(index);
    });
    return { roots, children };
}

export function serializeLocationsForSave(rows) {
    return (rows || [])
        .map((row) => {
            const out = {};
            ['id', 'name', 'parent', 'description'].forEach((key) => { out[key] = String(row?.[key] || '').trim(); });
            ['held_by', 'house_rules', 'after_dark'].forEach((key) => {
                const text = String(row?.[key] || '').trim();
                if (text) out[key] = text;
            });
            const ways = textToWays(row?.leads_to);
            if (ways.length) out.leads_to = ways;
            return out;
        })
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
        held_by: String(row?.held_by || ''),
        house_rules: String(row?.house_rules || ''),
        after_dark: String(row?.after_dark || ''),
        leads_to: waysToText(row?.leads_to),
    }));
}

function LocationTreeRow({
    locations,
    index,
    depth,
    selectedKey,
    onSelect,
    parentNames,
    holders,
    update,
    remove,
}) {
    const row = locations[index];
    if (!row) return null;
    const key = rowKey(row, index);
    const selected = selectedKey === key;
    const forest = locationForest(locations);
    const children = forest.children.get(index) || [];
    return (
        <li className="et-studio-stack__item" style={{ marginLeft: depth ? `${depth * 1.15}rem` : undefined }}>
            <div className="et-studio-stack__fields">
                <div className="et-studio-stack__pair">
                    <label className="et-studio-field">
                        <span className="et-studio-field__l">Name</span>
                        <input
                            type="text"
                            className="et-studio-input"
                            value={row.name || ''}
                            onChange={(e) => update(index, 'name', e.target.value)}
                            onFocus={() => onSelect(key)}
                            placeholder="Kitchen"
                        />
                    </label>
                    {selected ? (
                        <div className="et-studio-field">
                            <span className="et-studio-field__l" title="Place this sits inside. Empty if this is the site.">Parent</span>
                            <CustomSelect
                                value={String(row.parent || '')}
                                onChange={(next) => update(index, 'parent', next)}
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
                    ) : null}
                </div>
                <label className="et-studio-field">
                    <span className="et-studio-field__head">
                        <span className="et-studio-field__l">Description</span>
                        <span className="et-studio-field__meta">
                            Recommended: {(row.description || '').length}/250 chars
                        </span>
                    </span>
                    <textarea
                        className="et-studio-textarea"
                        rows={2}
                        value={row.description || ''}
                        onChange={(e) => update(index, 'description', e.target.value)}
                        onFocus={() => onSelect(key)}
                        placeholder="A cramped galley with a window on the alley."
                    />
                </label>
                {selected ? (
                    <>
                        <div className="et-studio-field">
                            <span className="et-studio-field__l">Held by</span>
                            <StudioSuggestInput
                                value={row.held_by || ''}
                                onChange={(value) => update(index, 'held_by', value)}
                                suggestions={holders}
                                placeholder="A faction or a person"
                                aria-label="Held by"
                            />
                        </div>
                        {DETAIL_FIELDS.map(([field, label, placeholder]) => (
                            <label key={field} className="et-studio-field">
                                <span className="et-studio-field__l">{label}</span>
                                <textarea
                                    className="et-studio-textarea"
                                    rows={2}
                                    value={row[field] || ''}
                                    onChange={(e) => update(index, field, e.target.value)}
                                    placeholder={placeholder}
                                />
                            </label>
                        ))}
                    </>
                ) : null}
            </div>
            <GhostButton
                type="button"
                className="et-icon-action et-icon-action--remove"
                onClick={() => remove(index)}
                title="Remove location"
                aria-label="Remove location"
            >
                <Icons.Trash aria-hidden />
            </GhostButton>
            {children.length > 0 ? (
                <ul className="et-studio-stack">
                    {children.map((child) => (
                        <LocationTreeRow
                            key={rowKey(locations[child], child)}
                            locations={locations}
                            index={child}
                            depth={depth + 1}
                            selectedKey={selectedKey}
                            onSelect={onSelect}
                            parentNames={parentNames}
                            holders={holders}
                            update={update}
                            remove={remove}
                        />
                    ))}
                </ul>
            ) : null}
        </li>
    );
}

export default function LocationsEditor({ locations, onChange, holders = [] }) {
    const nextClientId = useRef(0);
    const [jsonMode, setJsonMode] = useState(false);
    const [jsonText, setJsonText] = useState('');
    const [jsonErr, setJsonErr] = useState('');
    const [selectedKey, setSelectedKey] = useState('');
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
        setJsonText(jsonEditorValue(serializeLocationsForSave(locations)));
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
            mark="Optional"
            hint="The narrator reads all of this when a scene is there. Click into a place for who holds it, its house rules, what changes after dark, and the ways out. A room without its own uses the ones of the place around it."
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
                            {locationForest(locations).roots.map((index) => (
                                <LocationTreeRow
                                    key={rowKey(locations[index], index)}
                                    locations={locations}
                                    index={index}
                                    depth={0}
                                    selectedKey={selectedKey}
                                    onSelect={setSelectedKey}
                                    parentNames={parentNames}
                                    holders={holders}
                                    update={update}
                                    remove={remove}
                                />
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
