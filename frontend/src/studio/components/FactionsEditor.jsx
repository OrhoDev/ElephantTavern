import { useRef, useState } from 'react';
import GhostButton from '../../components/ui/GhostButton';
import { Icons } from '../../components/ui/Icons';
import { JsonToggleButton, JsonEditorPane } from './JsonPasteImport';
import StudioPanelGroup from './StudioPanelGroup';
import StudioTagsField from './StudioTagsField';
import { useDebouncedEffect } from '../utils/useDebouncedEffect';
import { jsonEditorValue, WORLD_JSON_EXAMPLES } from '../utils/_worldImport';

const PLAYER = '{{user}}';
const NAME_LISTS = ['members', 'allies', 'enemies'];

function toField(raw) {
    return Array.isArray(raw) ? raw.filter(Boolean).join(', ') : String(raw || '');
}

function toList(raw) {
    return String(raw || '').split(/[,;]/).map((part) => part.trim()).filter(Boolean);
}

export function normalizeFactionRows(raw) {
    const list = Array.isArray(raw) ? raw : raw?.factions;
    if (!Array.isArray(list)) return [];
    return list.filter((row) => row && typeof row === 'object').map((row, i) => ({
        _clientId: row._clientId || row.id || `faction-${i}`,
        id: String(row.id || '').trim(),
        name: String(row.name || ''),
        description: String(row.description || ''),
        goals: Array.isArray(row.goals) ? row.goals.filter(Boolean).join('; ') : String(row.goals || ''),
        members: toField(row.members),
        allies: toField(row.allies),
        enemies: toField(row.enemies),
    }));
}

export function serializeFactionsForSave(rows) {
    return (rows || []).filter((row) => String(row?.name || '').trim()).map((row) => {
        const out = {
            name: row.name.trim(),
            description: String(row.description || '').trim(),
            goals: String(row.goals || '').trim(),
        };
        if (row.id) out.id = row.id;
        NAME_LISTS.forEach((key) => { out[key] = toList(row[key]); });
        return out;
    });
}

function parseFactionsJson(parsed) {
    if (!Array.isArray(parsed) && !Array.isArray(parsed?.factions)) {
        throw new Error('Expected a JSON array of factions');
    }
    return normalizeFactionRows(parsed);
}

export default function FactionsEditor({ factions, onChange, roster = [] }) {
    const nextClientId = useRef(0);
    const [jsonMode, setJsonMode] = useState(false);
    const [jsonText, setJsonText] = useState('');
    const [jsonErr, setJsonErr] = useState('');
    const rows = factions || [];
    const people = [...roster.map((c) => c?.name).filter(Boolean), PLAYER];

    const addRow = () => {
        nextClientId.current += 1;
        onChange([...rows, ...normalizeFactionRows([{ _clientId: `new-faction-${nextClientId.current}` }])]);
    };
    const update = (i, field, value) => {
        onChange(rows.map((row, j) => (j === i ? { ...row, [field]: value } : row)));
    };
    const remove = (i) => onChange(rows.filter((_, j) => j !== i));

    const toggleJson = () => {
        if (!jsonMode) {
            setJsonText(jsonEditorValue(serializeFactionsForSave(rows)));
            setJsonErr('');
        }
        setJsonMode(!jsonMode);
    };

    useDebouncedEffect(() => {
        if (!jsonMode || !jsonText.trim()) return;
        try {
            onChange(parseFactionsJson(JSON.parse(jsonText)));
            setJsonErr('');
        } catch (e) {
            setJsonErr(e?.message || 'Invalid JSON');
        }
    }, [jsonMode, jsonText, onChange], 700);

    const textField = (row, i, field, label, placeholder) => (
        <label className="et-studio-field">
            <span className="et-studio-field__l">{label}</span>
            <textarea
                className="et-studio-textarea"
                rows={2}
                value={row[field] || ''}
                onChange={(e) => update(i, field, e.target.value)}
                placeholder={placeholder}
            />
        </label>
    );
    const tagsField = (row, i, field, label, suggestions, placeholder) => (
        <div className="et-studio-field">
            <span className="et-studio-field__l">{label}</span>
            <StudioTagsField
                value={row[field]}
                onChange={(value) => update(i, field, value)}
                suggestions={suggestions}
                placeholder={placeholder}
            />
        </div>
    );

    return (
        <StudioPanelGroup
            title="Factions"
            mark="Optional"
            hint="Groups people belong to. The narrator reads these openly, so put hidden plans in Secrets and give the faction's name as the audience: every member then knows."
            defaultOpen={false}
            trail={rows.length ? String(rows.length) : null}
            actions={<JsonToggleButton active={jsonMode} onClick={toggleJson} title="Edit factions.json" />}
        >
            {jsonMode ? (
                <JsonEditorPane
                    value={jsonText}
                    onChange={(e) => { setJsonText(e.target.value); setJsonErr(''); }}
                    error={jsonErr}
                    placeholder={WORLD_JSON_EXAMPLES.factions}
                    rows={14}
                />
            ) : (
                <>
                    {rows.length === 0 ? (
                        <p className="et-studio-muted">None yet</p>
                    ) : (
                        <ul className="et-studio-stack">
                            {rows.map((row, i) => {
                                const others = rows.filter((_, j) => j !== i).map((r) => r.name.trim()).filter(Boolean);
                                return (
                                    <li key={row._clientId} className="et-studio-stack__item">
                                        <div className="et-studio-stack__fields">
                                            <label className="et-studio-field">
                                                <span className="et-studio-field__l">Name</span>
                                                <input
                                                    type="text"
                                                    className="et-studio-input"
                                                    value={row.name}
                                                    onChange={(e) => update(i, 'name', e.target.value)}
                                                    placeholder="Ash Guild"
                                                />
                                            </label>
                                            {textField(row, i, 'description', 'What it is', 'Runs the tolls and sells licenses.')}
                                            {textField(row, i, 'goals', 'What it wants', 'Every road through the crossing under its seal.')}
                                            {tagsField(row, i, 'members', 'Members', people, 'Add a character… {{user}} is the player')}
                                            <div className="et-studio-stack__pair">
                                                {tagsField(row, i, 'allies', 'Allies', others, 'Add a faction…')}
                                                {tagsField(row, i, 'enemies', 'Enemies', others, 'Add a faction…')}
                                            </div>
                                        </div>
                                        <GhostButton
                                            type="button"
                                            className="et-icon-action et-icon-action--remove"
                                            onClick={() => remove(i)}
                                            title="Remove faction"
                                            aria-label="Remove faction"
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
                        Add faction
                    </GhostButton>
                </>
            )}
        </StudioPanelGroup>
    );
}
