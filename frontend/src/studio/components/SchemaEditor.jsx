import { useState } from 'react';
import GhostButton from '../../components/ui/GhostButton';
import { Icons } from '../../components/ui/Icons';
import CustomSelect from '../../components/ui/CustomSelect';
import { JsonToggleButton, JsonEditorPane } from './JsonPasteImport';
import StudioPanelGroup from './StudioPanelGroup';
import { useDebouncedEffect } from '../utils/useDebouncedEffect';
import { normalizeCharacterSchemaRows, jsonEditorValue, WORLD_JSON_EXAMPLES } from '../utils/_worldImport';

const SCHEMA_EXAMPLE_ROWS = [
    { name: 'guild_standing', type: 'enum', values: ['none', 'provisional', 'member', 'officer', 'exile'] },
    { name: 'caravan_role', type: 'text', values: [] },
];

export default function SchemaEditor({ rows, onChange, onJsonModeChange }) {
    const [jsonMode, setJsonMode] = useState(false);
    const [jsonText, setJsonText] = useState('');
    const [jsonErr, setJsonErr] = useState('');

    const update = (i, patch) => onChange(rows.map((r, j) => (j === i ? { ...r, ...patch } : r)));
    const remove = (i) => onChange(rows.filter((_, j) => j !== i));
    const add = () => onChange([...rows, { name: '', type: 'text', values: [] }]);
    const loadExample = () => onChange([...SCHEMA_EXAMPLE_ROWS]);

    const toggleJson = () => {
        if (jsonMode) {
            setJsonMode(false);
            onJsonModeChange?.(false);
            return;
        }
        setJsonText(jsonEditorValue(rows));
        setJsonErr('');
        setJsonMode(true);
        onJsonModeChange?.(true);
    };

    useDebouncedEffect(() => {
        if (!jsonMode || !jsonText.trim()) return;
        try {
            onChange(normalizeCharacterSchemaRows(JSON.parse(jsonText)));
            setJsonErr('');
        } catch (e) {
            setJsonErr(e?.message || 'Invalid JSON');
        }
    }, [jsonMode, jsonText, onChange], 700);

    return (
        <StudioPanelGroup
            title="Character schema"
            mark="Optional"
            hint="Extra fields on every character."
            defaultOpen={false}
            trail={rows.length ? String(rows.length) : null}
            actions={<JsonToggleButton active={jsonMode} onClick={toggleJson} title="Edit character_schema" />}
        >
            {jsonMode ? (
                <JsonEditorPane
                    value={jsonText}
                    onChange={(e) => { setJsonText(e.target.value); setJsonErr(''); }}
                    error={jsonErr}
                    placeholder={WORLD_JSON_EXAMPLES.schema}
                    rows={14}
                />
            ) : (
                <>
                    <div className="et-studio-nav-scroll et-studio-nav-scroll--in-pane">
                        {rows.length === 0 ? (
                            <p className="et-studio-muted">None yet</p>
                        ) : null}
                        <ul className="et-studio-schema-list">
                            {rows.map((row, i) => (
                                <li key={i} className="et-studio-schema-row">
                                <input
                                    type="text"
                                    className="et-studio-input et-studio-input--sm"
                                    placeholder="field_name"
                                    value={row.name}
                                    onChange={(e) => update(i, { name: e.target.value })}
                                />
                                <CustomSelect
                                    className="et-studio-input--sm"
                                    value={row.type || 'text'}
                                    onChange={(v) => update(i, { type: v })}
                                    options={[
                                        { label: 'text', value: 'text' },
                                        { label: 'number', value: 'number' },
                                        { label: 'enum', value: 'enum' },
                                        { label: 'list', value: 'list' },
                                    ]}
                                />
                                {(row.type || 'text') === 'enum' ? (
                                    <input
                                        type="text"
                                        className="et-studio-input et-studio-input--grow"
                                        placeholder="Option A, Option B"
                                        value={Array.isArray(row.values) ? row.values.join(', ') : ''}
                                        onChange={(e) =>
                                            update(i, {
                                                values: e.target.value
                                                    .split(',')
                                                    .map((s) => s.trim())
                                                    .filter(Boolean),
                                            })
                                        }
                                    />
                                ) : (
                                    <span className="et-studio-schema-spacer" />
                                )}
                                <GhostButton
                                    type="button"
                                    className="et-icon-action et-icon-action--remove"
                                    onClick={() => remove(i)}
                                    title="Remove field"
                                    aria-label="Remove field"
                                >
                                    <Icons.Trash aria-hidden />
                                </GhostButton>
                                </li>
                            ))}
                        </ul>
                    </div>
                    <div className="et-studio-schema-actions">
                        <GhostButton type="button" className="et-studio-btn et-studio-btn--sm" onClick={add}>
                            <Icons.Plus className="et-studio-chip__icon" aria-hidden />
                            Add field
                        </GhostButton>
                        {!rows.length ? (
                            <GhostButton type="button" className="et-studio-btn et-studio-btn--ghost" onClick={loadExample}>
                                Load example
                            </GhostButton>
                        ) : null}
                    </div>
                </>
            )}
        </StudioPanelGroup>
    );
}
