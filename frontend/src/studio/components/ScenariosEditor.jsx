import { useRef, useState } from 'react';
import GhostButton from '../../components/ui/GhostButton';
import { Icons } from '../../components/ui/Icons';
import { JsonToggleButton, JsonEditorPane } from './JsonPasteImport';
import StudioPanelGroup from './StudioPanelGroup';
import { useDebouncedEffect } from '../utils/useDebouncedEffect';
import { jsonEditorValue, WORLD_JSON_EXAMPLES } from '../utils/_worldImport';

function emptyRow(clientId) {
    return { _clientId: clientId, title: '', scenario: '' };
}

function rowKey(row, index) {
    return String(row?._clientId || `scenario-${index}`);
}

function scenariosForJson(rows) {
    return (rows || [])
        .map((row) => ({
            title: String(row?.title || '').trim(),
            scenario: String(row?.scenario || '').trim(),
        }))
        .filter((row) => row.title || row.scenario);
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
    }));
}

export default function ScenariosEditor({ scenarios, onChange }) {
    const nextClientId = useRef(0);
    const [jsonMode, setJsonMode] = useState(false);
    const [jsonText, setJsonText] = useState('');
    const [jsonErr, setJsonErr] = useState('');

    const addRow = () => {
        nextClientId.current += 1;
        onChange([...(scenarios || []), emptyRow(`scenario-${nextClientId.current}`)]);
    };
    const update = (i, field, value) => {
        const next = (scenarios || []).map((row, j) => (j === i ? { ...row, [field]: value } : row));
        onChange(next);
    };
    const remove = (i) => onChange((scenarios || []).filter((_, j) => j !== i));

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
            hint="Opening presets for players."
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
