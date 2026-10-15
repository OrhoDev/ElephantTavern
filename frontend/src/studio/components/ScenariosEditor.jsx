import { useMemo, useRef, useState } from 'react';
import CustomSelect from '../../components/ui/CustomSelect';
import { EtRow, EtRowItem, EtRowList } from '../../components/ui/EtRow';
import GhostButton from '../../components/ui/GhostButton';
import { Icons } from '../../components/ui/Icons';
import { JsonToggleButton, JsonEditorPane } from './JsonPasteImport';
import StudioPanelGroup from './StudioPanelGroup';
import { useDebouncedEffect } from '../utils/useDebouncedEffect';
import { jsonEditorValue, WORLD_JSON_EXAMPLES } from '../utils/_worldImport';
import { normalizeScenarioCharacters } from '../utils/startingScenarios';

function emptyRow(clientId) {
    return { _clientId: clientId, title: '', scenario: '', location: '', characters: [] };
}

function rowKey(row, index) {
    return String(row?._clientId || `scenario-${index}`);
}

function scenariosForJson(rows) {
    return (rows || [])
        .map((row) => {
            const title = String(row?.title || '').trim();
            const scenario = String(row?.scenario || '').trim();
            const location = String(row?.location || '').trim();
            const characters = normalizeScenarioCharacters(row?.characters);
            if (!title && !scenario && !location && !characters.length) return null;
            return {
                title,
                scenario,
                ...(location ? { location } : {}),
                ...(characters.length ? { characters } : {}),
            };
        })
        .filter(Boolean);
}

function characterSelected(selected, entry) {
    const id = String(entry?.char_id || entry?.char_key || '').trim().toLowerCase();
    const name = String(entry?.name || '').trim().toLowerCase();
    return (selected || []).some((item) => {
        const key = String(item || '').trim().toLowerCase();
        return Boolean(key) && (key === id || key === name);
    });
}

export function normalizeScenarioFormRows(parsed) {
    let list = [];
    if (Array.isArray(parsed)) {
        list = parsed;
    } else if (parsed && typeof parsed === 'object' && Array.isArray(parsed.scenarios)) {
        list = parsed.scenarios;
    } else {
        throw new Error('Expected a JSON array of scenarios');
    }
    return list.map((row, i) => ({
        _clientId: row?._clientId || `scenario-${i}`,
        title: String(row?.title || '').trim(),
        scenario: String(row?.scenario || row?.opening || '').trim(),
        location: String(row?.location || '').trim(),
        characters: normalizeScenarioCharacters(row?.characters),
    }));
}

export default function ScenariosEditor({ scenarios, onChange, roster = [], locations = [] }) {
    const nextClientId = useRef(0);
    const [jsonMode, setJsonMode] = useState(false);
    const [jsonText, setJsonText] = useState('');
    const [jsonErr, setJsonErr] = useState('');

    const rosterEntries = (roster || [])
        .map((entry) => ({
            char_id: String(entry?.char_id || entry?.char_key || '').trim(),
            name: String(entry?.name || entry?.char_id || entry?.char_key || '').trim(),
        }))
        .filter((entry) => entry.name);
    const locationNames = (locations || [])
        .map((row) => String(row?.name || '').trim())
        .filter(Boolean);

    const addRow = () => {
        nextClientId.current += 1;
        onChange([...(scenarios || []), emptyRow(`scenario-${nextClientId.current}`)]);
    };
    const update = (i, field, value) => {
        const next = (scenarios || []).map((row, j) => (j === i ? { ...row, [field]: value } : row));
        onChange(next);
    };
    const addCharacter = (i, label) => {
        const name = String(label || '').trim();
        if (!name) return;
        const row = (scenarios || [])[i] || {};
        const current = normalizeScenarioCharacters(row.characters);
        if (characterSelected(current, { name, char_id: name })) return;
        update(i, 'characters', [...current, name]);
    };
    const removeCharacter = (i, label) => {
        const key = String(label || '').trim().toLowerCase();
        if (!key) return;
        const row = (scenarios || [])[i] || {};
        const current = normalizeScenarioCharacters(row.characters);
        update(
            i,
            'characters',
            current.filter((item) => String(item || '').trim().toLowerCase() !== key),
        );
    };
    const remove = (i) => onChange((scenarios || []).filter((_, j) => j !== i));

    const locationOptions = useMemo(() => {
        const opts = [{ value: '', label: '— (keep Deploy pick) —' }];
        locationNames.forEach((name) => opts.push({ value: name, label: name }));
        return opts;
    }, [locationNames]);

    const toggleJson = () => {
        if (jsonMode) {
            setJsonMode(false);
            return;
        }
        setJsonText(jsonEditorValue(scenariosForJson(scenarios)));
        setJsonErr('');
        setJsonMode(true);
    };

    useDebouncedEffect(() => {
        if (!jsonMode || !jsonText.trim()) return;
        try {
            onChange(normalizeScenarioFormRows(JSON.parse(jsonText)));
            setJsonErr('');
        } catch (e) {
            setJsonErr(e?.message || 'Invalid JSON');
        }
    }, [jsonMode, jsonText, onChange], 700);

    return (
        <StudioPanelGroup
            title="Scenarios"
            hint="Opening is the first message. Location and characters fill Deploy when set; leave them blank to keep whatever the player already picked."
            defaultOpen={false}
            trail={scenarios?.length ? String(scenarios.length) : null}
            actions={<JsonToggleButton active={jsonMode} onClick={toggleJson} title="Edit scenarios.json" />}
        >
            {jsonMode ? (
                <JsonEditorPane
                    value={jsonText}
                    onChange={(e) => { setJsonText(e.target.value); setJsonErr(''); }}
                    error={jsonErr}
                    placeholder={WORLD_JSON_EXAMPLES.scenarios}
                    rows={14}
                />
            ) : (
                <>
                    {(scenarios || []).length === 0 ? (
                        <p className="et-studio-muted">None yet</p>
                    ) : (
                        <ul className="et-studio-stack">
                            {(scenarios || []).map((row, i) => (
                                <li key={rowKey(row, i)} className="et-studio-stack__item">
                                    <div className="et-studio-stack__fields">
                                        <label className="et-studio-field">
                                            <span className="et-studio-field__l">Title</span>
                                            <input
                                                type="text"
                                                className="et-studio-input"
                                                value={row.title || ''}
                                                onChange={(e) => update(i, 'title', e.target.value)}
                                                placeholder="Morning at home"
                                            />
                                        </label>
                                        <label className="et-studio-field">
                                            <span className="et-studio-field__l" title="What is happening at session start">Opening</span>
                                            <textarea
                                                className="et-studio-textarea"
                                                rows={3}
                                                value={row.scenario || ''}
                                                onChange={(e) => update(i, 'scenario', e.target.value)}
                                                placeholder="They are packing to leave."
                                            />
                                        </label>
                                        <div className="et-studio-field">
                                            <span className="et-studio-field__l">Location</span>
                                            {locationNames.length ? (
                                                <CustomSelect
                                                    value={String(row.location || '')}
                                                    onChange={(next) => update(i, 'location', next)}
                                                    options={
                                                        row.location
                                                        && !locationNames.includes(String(row.location || '').trim())
                                                            ? [
                                                                ...locationOptions,
                                                                {
                                                                    value: String(row.location).trim(),
                                                                    label: String(row.location).trim(),
                                                                },
                                                            ]
                                                            : locationOptions
                                                    }
                                                    placeholder="Select location…"
                                                    searchable
                                                    sortOptions
                                                    searchPlaceholder="Search locations…"
                                                    aria-label="Scenario location"
                                                />
                                            ) : (
                                                <input
                                                    type="text"
                                                    className="et-studio-input"
                                                    value={row.location || ''}
                                                    onChange={(e) => update(i, 'location', e.target.value)}
                                                    placeholder="Crossing Gate"
                                                />
                                            )}
                                        </div>
                                        <div className="et-studio-field">
                                            <span className="et-studio-field__l">Characters</span>
                                            {(() => {
                                                const selected = normalizeScenarioCharacters(row.characters);
                                                const available = rosterEntries.filter(
                                                    (entry) => !characterSelected(selected, entry),
                                                );
                                                return (
                                                    <>
                                                        {available.length ? (
                                                            <CustomSelect
                                                                value=""
                                                                placeholder="Add cast character…"
                                                                searchable
                                                                sortOptions
                                                                searchPlaceholder="Search characters…"
                                                                options={available.map((entry) => ({
                                                                    value: entry.name,
                                                                    label: entry.name,
                                                                }))}
                                                                onChange={(next) => addCharacter(i, next)}
                                                                aria-label="Add scenario character"
                                                            />
                                                        ) : null}
                                                        <div className="et-studio-nav-scroll et-studio-nav-scroll--in-pane">
                                                            {selected.length === 0 ? (
                                                                <p className="et-studio-muted">
                                                                    {rosterEntries.length
                                                                        ? 'None — Deploy keeps its cast if blank.'
                                                                        : 'No world cast linked yet.'}
                                                                </p>
                                                            ) : null}
                                                            {selected.length ? (
                                                                <EtRowList>
                                                                    {selected.map((name) => (
                                                                        <EtRowItem key={name}>
                                                                            <EtRow
                                                                                actions={(
                                                                                    <GhostButton
                                                                                        type="button"
                                                                                        className="et-icon-action et-icon-action--remove"
                                                                                        onClick={() => removeCharacter(i, name)}
                                                                                        title={`Remove ${name}`}
                                                                                        aria-label={`Remove ${name}`}
                                                                                    >
                                                                                        <Icons.Trash aria-hidden />
                                                                                    </GhostButton>
                                                                                )}
                                                                            >
                                                                                <span className="et-row__title">{name}</span>
                                                                            </EtRow>
                                                                        </EtRowItem>
                                                                    ))}
                                                                </EtRowList>
                                                            ) : null}
                                                        </div>
                                                        {!rosterEntries.length ? (
                                                            <input
                                                                type="text"
                                                                className="et-studio-input"
                                                                value={selected.join(', ')}
                                                                onChange={(e) => update(
                                                                    i,
                                                                    'characters',
                                                                    normalizeScenarioCharacters(e.target.value),
                                                                )}
                                                                placeholder="Names or keys, comma separated"
                                                                aria-label="Scenario characters"
                                                            />
                                                        ) : null}
                                                    </>
                                                );
                                            })()}
                                        </div>
                                    </div>
                                    <GhostButton
                                        type="button"
                                        className="et-icon-action et-icon-action--remove"
                                        onClick={() => remove(i)}
                                        title="Remove scenario"
                                        aria-label="Remove scenario"
                                    >
                                        <Icons.Trash aria-hidden />
                                    </GhostButton>
                                </li>
                            ))}
                        </ul>
                    )}

                    <GhostButton type="button" className="et-studio-btn et-studio-btn--sm" onClick={addRow}>
                        <Icons.Plus className="et-studio-chip__icon" aria-hidden />
                        Add scenario
                    </GhostButton>
                </>
            )}
        </StudioPanelGroup>
    );
}
