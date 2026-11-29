import { useMemo, useRef, useState } from 'react';
import CustomSelect from '../../components/ui/CustomSelect';
import { EtRowList } from '../../components/ui/EtRow';
import GhostButton from '../../components/ui/GhostButton';
import { Icons } from '../../components/ui/Icons';
import { JsonToggleButton, JsonEditorPane } from './JsonPasteImport';
import StudioPanelGroup from './StudioPanelGroup';
import StudioCharacterRow from './StudioCharacterRow';
import { useDebouncedEffect } from '../utils/useDebouncedEffect';
import { jsonEditorValue, WORLD_JSON_EXAMPLES } from '../utils/_worldImport';
import {
    normalizeScenarioCharacters,
    normalizeScenarioEntry,
    presetContext,
    presetFirstMessage,
} from '../utils/startingScenarios';

function emptyRow(clientId) {
    return {
        _clientId: clientId,
        title: '',
        first_message: '',
        context: '',
        location: '',
        characters: [],
    };
}

function rowKey(row, index) {
    return String(row?._clientId || `scenario-${index}`);
}

function scenariosForJson(rows) {
    return (rows || [])
        .map((row) => {
            const title = String(row?.title || '').trim();
            const first_message = presetFirstMessage(row);
            const context = Object.prototype.hasOwnProperty.call(row || {}, 'context')
                ? String(row?.context || '').trim()
                : presetContext(row);
            const location = String(row?.location || '').trim();
            const characters = normalizeScenarioCharacters(row?.characters);
            if (!title && !first_message && !context && !location && !characters.length) return null;
            return {
                title,
                first_message,
                context,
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
    return list.map((row, i) => {
        const norm = normalizeScenarioEntry(row) || {};
        return {
            _clientId: row?._clientId || `scenario-${i}`,
            title: String(row?.title || norm.title || '').trim(),
            first_message: String(norm.first_message || '').trim(),
            context: String(norm.context || '').trim(),
            location: String(row?.location || norm.location || '').trim(),
            characters: normalizeScenarioCharacters(row?.characters ?? norm.characters),
        };
    });
}

export default function ScenariosEditor({
    scenarios,
    onChange,
    roster = [],
    locations = [],
    showCharacters = true,
    jsonTitle = 'Edit scenarios.json',
    apiBase = '',
    worldId = '',
}) {
    const nextClientId = useRef(0);
    const [jsonMode, setJsonMode] = useState(false);
    const [jsonText, setJsonText] = useState('');
    const [jsonErr, setJsonErr] = useState('');

    const rosterEntries = (roster || [])
        .map((entry) => ({
            char_id: String(entry?.char_id || entry?.char_key || '').trim(),
            name: String(entry?.name || entry?.char_id || entry?.char_key || '').trim(),
            portrait_url: entry?.portrait_url || entry?.portrait || '',
            portrait: entry?.portrait || '',
            world_id: entry?.world_id || worldId || '',
        }))
        .filter((entry) => entry.name);

    const rosterByLabel = useMemo(() => {
        const map = new Map();
        rosterEntries.forEach((entry) => {
            const id = String(entry.char_id || '').trim().toLowerCase();
            const name = String(entry.name || '').trim().toLowerCase();
            if (id) map.set(id, entry);
            if (name) map.set(name, entry);
        });
        return map;
    }, [rosterEntries]);

    const resolveRosterEntry = (label) => {
        const key = String(label || '').trim().toLowerCase();
        return rosterByLabel.get(key) || { name: String(label || '').trim() };
    };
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

    const hint = showCharacters
        ? 'Optional openings for Deploy. First message is what the player sees; context steers the narrator early on. Location and cast can fill Deploy when set.'
        : 'Optional openings for Deploy. First message is what the player sees; context steers the narrator early on. Location can fill Deploy when set.';

    return (
        <StudioPanelGroup
            title="Scenarios"
            mark="Optional"
            hint={hint}
            defaultOpen={false}
            trail={scenarios?.length ? String(scenarios.length) : null}
            actions={<JsonToggleButton active={jsonMode} onClick={toggleJson} title={jsonTitle} />}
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
                            {(scenarios || []).map((row, i) => {
                                const firstMessage = Object.prototype.hasOwnProperty.call(row || {}, 'first_message')
                                    ? String(row.first_message || '')
                                    : presetFirstMessage(row);
                                const contextValue = Object.prototype.hasOwnProperty.call(row || {}, 'context')
                                    ? String(row.context || '')
                                    : presetContext(row);
                                return (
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
                                        {showCharacters ? (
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
                                                            <div className={selected.length ? 'et-studio-nav-scroll et-studio-nav-scroll--sm' : ''}>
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
                                                                            <StudioCharacterRow
                                                                                key={name}
                                                                                entry={resolveRosterEntry(name)}
                                                                                name={name}
                                                                                apiBase={apiBase}
                                                                                worldId={worldId}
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
                                                                            />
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
                                        ) : null}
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
                                        <label className="et-studio-field">
                                            <span className="et-studio-field__l" title="What the player sees at the start">First message</span>
                                            <textarea
                                                className="et-studio-textarea"
                                                rows={3}
                                                value={firstMessage}
                                                onChange={(e) => update(i, 'first_message', e.target.value)}
                                                placeholder="They are packing to leave."
                                            />
                                        </label>
                                        <label className="et-studio-field">
                                            <span className="et-studio-field__l" title="Steers the narrator at the start; drops once the chat has enough history">Context</span>
                                            <textarea
                                                className="et-studio-textarea"
                                                rows={3}
                                                value={contextValue}
                                                onChange={(e) => update(i, 'context', e.target.value)}
                                                placeholder="Stakes, tone, what just happened — for the narrator, not reprinted."
                                            />
                                        </label>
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
                                );
                            })}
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
