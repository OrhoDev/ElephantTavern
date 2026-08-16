import { useState } from 'react';
import GhostButton from '../../components/ui/GhostButton';
import { Icons } from '../../components/ui/Icons';
import StudioPanelGroup from './StudioPanelGroup';
import { JsonToggleButton, JsonEditorPane } from './JsonPasteImport';
import { jsonEditorValue, WORLD_JSON_EXAMPLES } from '../utils/_worldImport';

const PRESET_KEYS = ['downtime', 'tier1', 'tier2', 'tier3'];

function rowsFromData(data) {
    if (!data || typeof data !== 'object' || Array.isArray(data)) return [];
    return Object.entries(data).map(([key, val]) => {
        const entry = val && typeof val === 'object' ? val : {};
        return {
            key,
            input: String(entry.input || ''),
            output: String(entry.output || ''),
        };
    });
}

function dataFromRows(rows) {
    const out = {};
    for (const row of rows || []) {
        const key = String(row.key || '').trim();
        if (!key) continue;
        out[key] = {
            input: String(row.input || ''),
            output: String(row.output || ''),
        };
    }
    return out;
}

function nextKey(existing) {
    const used = new Set((existing || []).map((r) => String(r.key || '').trim()));
    for (const key of PRESET_KEYS) {
        if (!used.has(key)) return key;
    }
    let n = 1;
    while (used.has(`example_${n}`)) n += 1;
    return `example_${n}`;
}

function exampleLabel(row, index) {
    const key = String(row.key || '').trim();
    if (key) return key;
    return `Example ${index + 1}`;
}

export default function NarratorExamplesEditor({ data, onChange, onJsonModeChange }) {
    const [openIndex, setOpenIndex] = useState(null);
    const [jsonMode, setJsonMode] = useState(false);
    const [jsonText, setJsonText] = useState('');
    const [jsonErr, setJsonErr] = useState('');
    const rows = rowsFromData(data);

    const setJsonModeTracked = (next) => {
        setJsonMode(next);
        onJsonModeChange?.(next);
    };

    const update = (i, patch) => {
        const next = rows.map((row, j) => (j === i ? { ...row, ...patch } : row));
        onChange(dataFromRows(next));
    };

    const remove = (i) => {
        onChange(dataFromRows(rows.filter((_, j) => j !== i)));
        setOpenIndex((prev) => {
            if (prev === null) return null;
            if (prev === i) return null;
            if (prev > i) return prev - 1;
            return prev;
        });
    };

    const add = () => {
        const next = [...rows, { key: nextKey(rows), input: '', output: '' }];
        onChange(dataFromRows(next));
        setOpenIndex(next.length - 1);
    };

    const enterJsonMode = () => {
        setJsonText(jsonEditorValue(data && typeof data === 'object' ? data : {}));
        setJsonErr('');
        setJsonModeTracked(true);
    };

    const exitJsonMode = () => {
        if (jsonText.trim()) {
            try {
                const parsed = JSON.parse(jsonText);
                if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) {
                    setJsonErr('Expected a JSON object of named examples.');
                    return;
                }
                onChange(parsed);
                setJsonErr('');
            } catch (e) {
                setJsonErr(e?.message || 'Invalid JSON');
                return;
            }
        }
        setJsonModeTracked(false);
    };

    const toggleJson = () => {
        if (jsonMode) exitJsonMode();
        else enterJsonMode();
    };

    return (
        <StudioPanelGroup
            title="Narrator examples"
            hint="Sample lines that steer narrator voice."
            defaultOpen={false}
            trail={rows.length ? String(rows.length) : null}
            actions={<JsonToggleButton active={jsonMode} onClick={toggleJson} title="examples.json" />}
        >
            {jsonMode ? (
                <JsonEditorPane
                    value={jsonText}
                    onChange={(e) => {
                        const text = e.target.value;
                        setJsonText(text);
                        if (!text.trim()) {
                            setJsonErr('');
                            return;
                        }
                        try {
                            const parsed = JSON.parse(text);
                            if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) {
                                setJsonErr('Expected a JSON object of named examples.');
                                return;
                            }
                            onChange(parsed);
                            setJsonErr('');
                        } catch (err) {
                            setJsonErr(err?.message || 'Invalid JSON');
                        }
                    }}
                    error={jsonErr}
                    placeholder={WORLD_JSON_EXAMPLES.examples}
                />
            ) : (
                <>
                    <div className="et-studio-panel-group-list">
                        {rows.length === 0 ? (
                            <p className="et-studio-muted">None yet</p>
                        ) : null}
                        {rows.map((row, i) => (
                            <StudioPanelGroup
                                key={i}
                                nested
                                row
                                rowLg
                                flush
                                title={exampleLabel(row, i)}
                                trail={!row.output?.trim() ? 'Empty' : null}
                                open={openIndex === i}
                                onOpenChange={(next) => setOpenIndex(next ? i : null)}
                            >
                                <label className="et-studio-field et-studio-field--inline">
                                    <span className="et-studio-field__l">Id</span>
                                    <input
                                        className="et-studio-input et-studio-input--sm"
                                        value={row.key}
                                        placeholder="downtime"
                                        spellCheck={false}
                                        onChange={(e) => update(i, { key: e.target.value })}
                                    />
                                </label>
                                <label className="et-studio-field">
                                    <span className="et-studio-field__l">When</span>
                                    <textarea
                                        className="et-studio-textarea"
                                        rows={2}
                                        value={row.input}
                                        placeholder="The player asks about prices at the market."
                                        onChange={(e) => update(i, { input: e.target.value })}
                                    />
                                </label>
                                <label className="et-studio-field">
                                    <span className="et-studio-field__l">Narration</span>
                                    <textarea
                                        className="et-studio-textarea et-studio-textarea--lore"
                                        rows={5}
                                        value={row.output}
                                        placeholder={'<narration>\nThe stallkeeper weighs a pinch on brass scales.\n</narration>'}
                                        onChange={(e) => update(i, { output: e.target.value })}
                                    />
                                </label>
                                <div className="et-studio-panel-group__actions">
                                    <GhostButton
                                        type="button"
                                        className="et-icon-action et-icon-action--remove"
                                        onClick={() => remove(i)}
                                        title="Remove example"
                                        aria-label="Remove example"
                                    >
                                        <Icons.Trash aria-hidden />
                                    </GhostButton>
                                </div>
                            </StudioPanelGroup>
                        ))}
                    </div>
                    <GhostButton type="button" className="et-studio-btn et-studio-btn--sm" onClick={add}>
                        <Icons.Plus className="et-studio-chip__icon" aria-hidden />
                        Add example
                    </GhostButton>
                </>
            )}
        </StudioPanelGroup>
    );
}
