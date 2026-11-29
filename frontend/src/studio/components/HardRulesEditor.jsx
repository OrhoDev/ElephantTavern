import { useRef, useState } from 'react';
import GhostButton from '../../components/ui/GhostButton';
import { Icons } from '../../components/ui/Icons';
import { JsonToggleButton, JsonEditorPane } from './JsonPasteImport';
import StudioPanelGroup from './StudioPanelGroup';
import { useDebouncedEffect } from '../utils/useDebouncedEffect';
import { jsonEditorValue, WORLD_JSON_EXAMPLES } from '../utils/_worldImport';

const HARD_RULE_MAX = 300;

function emptyRow(clientId) {
    return { _clientId: clientId, id: '', text: '' };
}

function rowKey(row, index) {
    return String(row?._clientId || row?.id || `hard-rule-${index}`);
}

function hardRulesForJson(rows) {
    return (rows || [])
        .map((row) => {
            const text = String(row?.text || '').trim();
            if (!text) return null;
            const id = String(row?.id || '').trim();
            return id ? { id, text: text.slice(0, HARD_RULE_MAX) } : { text: text.slice(0, HARD_RULE_MAX) };
        })
        .filter(Boolean);
}

export function normalizeHardRuleFormRows(parsed) {
    let list = [];
    if (Array.isArray(parsed)) {
        list = parsed;
    } else if (parsed && typeof parsed === 'object' && Array.isArray(parsed.hard_rules)) {
        list = parsed.hard_rules;
    } else {
        throw new Error('Expected a JSON array of hard rules');
    }
    return list.map((row, i) => {
        if (typeof row === 'string') {
            return {
                _clientId: `hard-rule-${i}`,
                id: '',
                text: row.trim().slice(0, HARD_RULE_MAX),
            };
        }
        return {
            _clientId: row?._clientId || row?.id || `hard-rule-${i}`,
            id: String(row?.id || '').trim(),
            text: String(row?.text || row?.rule_text || row?.rule || row?.body || '')
                .trim()
                .slice(0, HARD_RULE_MAX),
        };
    });
}

export default function HardRulesEditor({ hardRules, onChange }) {
    const nextClientId = useRef(0);
    const [jsonMode, setJsonMode] = useState(false);
    const [jsonText, setJsonText] = useState('');
    const [jsonErr, setJsonErr] = useState('');

    const addRow = () => {
        nextClientId.current += 1;
        onChange([...(hardRules || []), emptyRow(`hard-rule-${nextClientId.current}`)]);
    };
    const update = (i, field, value) => {
        const next = (hardRules || []).map((row, j) => (j === i ? { ...row, [field]: value } : row));
        onChange(next);
    };
    const remove = (i) => onChange((hardRules || []).filter((_, j) => j !== i));

    const toggleJson = () => {
        if (jsonMode) {
            setJsonMode(false);
            return;
        }
        setJsonText(jsonEditorValue(hardRulesForJson(hardRules)));
        setJsonErr('');
        setJsonMode(true);
    };

    useDebouncedEffect(() => {
        if (!jsonMode || !jsonText.trim()) return;
        try {
            onChange(normalizeHardRuleFormRows(JSON.parse(jsonText)));
            setJsonErr('');
        } catch (e) {
            setJsonErr(e?.message || 'Invalid JSON');
        }
    }, [jsonMode, jsonText, onChange], 700);

    const count = (hardRules || []).filter((row) => String(row?.text || '').trim()).length;

    return (
        <StudioPanelGroup
            title="Hard rules"
            mark="Optional"
            hint="Rules the referee must not break. Not lore. Max 300 characters each."
            defaultOpen={false}
            trail={count ? String(count) : null}
            actions={<JsonToggleButton active={jsonMode} onClick={toggleJson} title="Edit hard_rules.json" />}
        >
            {jsonMode ? (
                <JsonEditorPane
                    value={jsonText}
                    onChange={(e) => { setJsonText(e.target.value); setJsonErr(''); }}
                    error={jsonErr}
                    placeholder={WORLD_JSON_EXAMPLES.hard_rules}
                    rows={14}
                />
            ) : (
                <>
                    {(hardRules || []).length === 0 ? (
                        <p className="et-studio-muted">None yet</p>
                    ) : (
                        <ul className="et-studio-stack">
                            {(hardRules || []).map((row, i) => (
                                <li key={rowKey(row, i)} className="et-studio-stack__item">
                                    <div className="et-studio-stack__fields">
                                        <label className="et-studio-field">
                                            <span className="et-studio-field__l">Id (optional)</span>
                                            <input
                                                type="text"
                                                className="et-studio-input"
                                                value={row.id || ''}
                                                onChange={(e) => update(i, 'id', e.target.value)}
                                                placeholder="no-flight"
                                            />
                                        </label>
                                        <label className="et-studio-field">
                                            <span className="et-studio-field__l">
                                                Rule
                                                {' '}
                                                <span className="et-studio-muted">
                                                    {String(row.text || '').length}/{HARD_RULE_MAX}
                                                </span>
                                            </span>
                                            <textarea
                                                className="et-studio-textarea"
                                                rows={2}
                                                maxLength={HARD_RULE_MAX}
                                                value={row.text || ''}
                                                onChange={(e) => update(i, 'text', e.target.value)}
                                                placeholder="Characters cannot fly unless a technique grants flight."
                                            />
                                        </label>
                                    </div>
                                    <GhostButton
                                        type="button"
                                        className="et-icon-action et-icon-action--remove"
                                        onClick={() => remove(i)}
                                        title="Remove rule"
                                        aria-label="Remove rule"
                                    >
                                        <Icons.Trash aria-hidden />
                                    </GhostButton>
                                </li>
                            ))}
                        </ul>
                    )}

                    <GhostButton type="button" className="et-studio-btn et-studio-btn--sm" onClick={addRow}>
                        <Icons.Plus className="et-studio-chip__icon" aria-hidden />
                        Add hard rule
                    </GhostButton>
                </>
            )}
        </StudioPanelGroup>
    );
}
