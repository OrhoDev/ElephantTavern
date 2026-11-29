import { useState } from 'react';
import GhostButton from '../../components/ui/GhostButton';
import { Icons } from '../../components/ui/Icons';
import StudioPanelGroup from './StudioPanelGroup';
import { JsonToggleButton, JsonEditorPane } from './JsonPasteImport';
import { jsonEditorValue, WORLD_JSON_EXAMPLES } from '../utils/_worldImport';

function entriesFromBundle(data) {
    const entries = data?.entries;
    return Array.isArray(entries) ? entries : [];
}

function keysText(entry) {
    if (Array.isArray(entry?.keys)) return entry.keys.map((k) => String(k).trim()).filter(Boolean).join(', ');
    if (typeof entry?.keys === 'string') return entry.keys;
    return '';
}

function parseKeys(raw) {
    return String(raw || '')
        .split(/[\n,]+/)
        .map((s) => s.trim())
        .filter(Boolean);
}

function entryLabel(entry, index) {
    const name = String(entry?.comment || entry?.name || '').trim();
    if (name) return name;
    const first = parseKeys(keysText(entry))[0];
    if (first) return first;
    return `Trigger ${index + 1}`;
}

export default function EntityTriggersEditor({ data, onChange, onJsonModeChange }) {
    const [openIndex, setOpenIndex] = useState(null);
    const [jsonMode, setJsonMode] = useState(false);
    const [jsonText, setJsonText] = useState('');
    const [jsonErr, setJsonErr] = useState('');
    const entries = entriesFromBundle(data);

    const emit = (nextEntries) => {
        const bundle = (data && typeof data === 'object' && !Array.isArray(data)) ? { ...data } : {};
        bundle.entries = nextEntries;
        onChange(bundle);
    };

    const setJsonModeTracked = (next) => {
        setJsonMode(next);
        onJsonModeChange?.(next);
    };

    const update = (i, patch) => emit(entries.map((row, j) => (j === i ? { ...row, ...patch } : row)));
    const remove = (i) => {
        emit(entries.filter((_, j) => j !== i));
        setOpenIndex((prev) => {
            if (prev === null) return null;
            if (prev === i) return null;
            if (prev > i) return prev - 1;
            return prev;
        });
    };

    const add = () => {
        const next = [...entries, { id: '', keys: [], comment: '', content: '', constant: false }];
        emit(next);
        setOpenIndex(next.length - 1);
    };

    const enterJsonMode = () => {
        setJsonText(jsonEditorValue(data && typeof data === 'object' ? data : { entries: [] }));
        setJsonErr('');
        setJsonModeTracked(true);
    };

    const exitJsonMode = () => {
        if (jsonText.trim()) {
            try {
                const parsed = JSON.parse(jsonText);
                if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) {
                    setJsonErr('Expected a JSON object with an entries array.');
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
            title="Entity triggers"
            mark="Optional"
            hint="Lore when a name is mentioned."
            defaultOpen={false}
            trail={entries.length ? String(entries.length) : null}
            actions={<JsonToggleButton active={jsonMode} onClick={toggleJson} title="world_lore.json" />}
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
                                setJsonErr('Expected a JSON object with an entries array.');
                                return;
                            }
                            onChange(parsed);
                            setJsonErr('');
                        } catch (err) {
                            setJsonErr(err?.message || 'Invalid JSON');
                        }
                    }}
                    error={jsonErr}
                    placeholder={WORLD_JSON_EXAMPLES.world_lore}
                />
            ) : (
                <>
                    <div className="et-studio-panel-group-list">
                        {entries.length === 0 ? (
                            <p className="et-studio-muted">None yet</p>
                        ) : null}
                        {entries.map((row, i) => (
                            <StudioPanelGroup
                                key={i}
                                nested
                                row
                                rowLg
                                flush
                                title={entryLabel(row, i)}
                                trail={!String(row.content || '').trim() ? 'Empty' : null}
                                open={openIndex === i}
                                onOpenChange={(next) => setOpenIndex(next ? i : null)}
                            >
                                <label className="et-studio-field">
                                    <span className="et-studio-field__l">Name</span>
                                    <input
                                        className="et-studio-input"
                                        value={row.comment || ''}
                                        placeholder="Ember Market"
                                        onChange={(e) => update(i, { comment: e.target.value })}
                                    />
                                </label>
                                <label className="et-studio-field">
                                    <span className="et-studio-field__l">Keys</span>
                                    <input
                                        className="et-studio-input"
                                        value={keysText(row)}
                                        placeholder="ember market, the market"
                                        onChange={(e) => update(i, { keys: parseKeys(e.target.value) })}
                                    />
                                </label>
                                <label className="et-studio-field">
                                    <span className="et-studio-field__l">Text</span>
                                    <textarea
                                        className="et-studio-textarea et-studio-textarea--lore"
                                        rows={5}
                                        value={row.content || ''}
                                        placeholder="Open-air stalls. Guild officers patrol at noon."
                                        onChange={(e) => update(i, { content: e.target.value })}
                                    />
                                </label>
                                <div className="et-studio-panel-group__actions">
                                    <GhostButton
                                        type="button"
                                        className="et-icon-action et-icon-action--remove"
                                        onClick={() => remove(i)}
                                        title="Remove trigger"
                                        aria-label="Remove trigger"
                                    >
                                        <Icons.Trash aria-hidden />
                                    </GhostButton>
                                </div>
                            </StudioPanelGroup>
                        ))}
                    </div>
                    <GhostButton type="button" className="et-studio-btn et-studio-btn--sm" onClick={add}>
                        <Icons.Plus className="et-studio-chip__icon" aria-hidden />
                        Add trigger
                    </GhostButton>
                </>
            )}
        </StudioPanelGroup>
    );
}
