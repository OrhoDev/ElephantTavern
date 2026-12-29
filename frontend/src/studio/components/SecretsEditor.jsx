import { useRef, useState } from 'react';
import GhostButton from '../../components/ui/GhostButton';
import { Icons } from '../../components/ui/Icons';
import { JsonToggleButton, JsonEditorPane } from './JsonPasteImport';
import StudioPanelGroup from './StudioPanelGroup';
import { useDebouncedEffect } from '../utils/useDebouncedEffect';
import { jsonEditorValue, WORLD_JSON_EXAMPLES } from '../utils/_worldImport';

function audiencesToField(raw) {
    if (Array.isArray(raw)) return raw.filter(Boolean).join(', ');
    return String(raw || '');
}

function revealFlagsToField(reveal) {
    if (!reveal || typeof reveal !== 'object') return '';
    const flags = reveal.flags;
    if (Array.isArray(flags)) return flags.filter(Boolean).join(', ');
    return String(flags || '');
}

export function emptySecretRow(clientId) {
    return { _clientId: clientId, id: '', body: '', audiences: '', revealFlags: '' };
}

export function normalizeSecretFormRows(raw) {
    if (!Array.isArray(raw)) return [];
    return raw.map((row, i) => ({
        _clientId: row?._clientId || row?.id || `secret-${i}`,
        id: String(row?.id || '').trim(),
        body: String(row?.body || row?.text || row?.content || ''),
        audiences: audiencesToField(row?.audiences || row?.audience),
        revealFlags: revealFlagsToField(row?.reveal),
    }));
}

export function serializeSecretsForSave(rows) {
    return (rows || [])
        .map((row) => {
            const id = String(row?.id || '').trim();
            const body = String(row?.body || '').trim();
            if (!id || !body) return null;
            const audiences = String(row?.audiences || '')
                .split(/[,;]/)
                .map((part) => part.trim())
                .filter(Boolean);
            const flags = String(row?.revealFlags || '')
                .split(/[,;]/)
                .map((part) => part.trim())
                .filter(Boolean);
            const secret = { id, body, audiences };
            if (flags.length) secret.reveal = { flags };
            return secret;
        })
        .filter(Boolean);
}

function parseSecretsJson(parsed) {
    let list = [];
    if (Array.isArray(parsed)) {
        list = parsed;
    } else if (parsed && typeof parsed === 'object') {
        if (Array.isArray(parsed.secrets)) list = parsed.secrets;
        else {
            list = Object.entries(parsed).map(([key, val]) => {
                if (val && typeof val === 'object' && !Array.isArray(val)) {
                    return { id: val.id || key, ...val };
                }
                return null;
            }).filter(Boolean);
        }
    } else {
        throw new Error('Expected a JSON array of secrets');
    }
    return normalizeSecretFormRows(list);
}

function rowKey(row, index) {
    return String(row?._clientId || row?.id || `secret-${index}`);
}

export default function SecretsEditor({ secrets, onChange }) {
    const nextClientId = useRef(0);
    const [jsonMode, setJsonMode] = useState(false);
    const [jsonText, setJsonText] = useState('');
    const [jsonErr, setJsonErr] = useState('');

    const addRow = () => {
        nextClientId.current += 1;
        onChange([...(secrets || []), emptySecretRow(`secret-${nextClientId.current}`)]);
    };
    const update = (i, field, value) => {
        const next = (secrets || []).map((row, j) => (j === i ? { ...row, [field]: value } : row));
        onChange(next);
    };
    const remove = (i) => onChange((secrets || []).filter((_, j) => j !== i));

    const toggleJson = () => {
        if (jsonMode) {
            setJsonMode(false);
            return;
        }
        setJsonText(jsonEditorValue(serializeSecretsForSave(secrets)));
        setJsonErr('');
        setJsonMode(true);
    };

    useDebouncedEffect(() => {
        if (!jsonMode || !jsonText.trim()) return;
        try {
            onChange(parseSecretsJson(JSON.parse(jsonText)));
            setJsonErr('');
        } catch (e) {
            setJsonErr(e?.message || 'Invalid JSON');
        }
    }, [jsonMode, jsonText, onChange], 700);

    return (
        <StudioPanelGroup
            title="Secrets"
            mark="Optional"
            hint="Private facts this character knows. Used for their intent, not spoken aloud."
            defaultOpen={false}
            trail={secrets?.length ? String(secrets.length) : null}
            actions={<JsonToggleButton active={jsonMode} onClick={toggleJson} title="Edit secrets JSON" />}
        >
            {jsonMode ? (
                <JsonEditorPane
                    value={jsonText}
                    onChange={(e) => { setJsonText(e.target.value); setJsonErr(''); }}
                    error={jsonErr}
                    placeholder={WORLD_JSON_EXAMPLES.secrets}
                    rows={14}
                />
            ) : (
                <>
                    {(secrets || []).length === 0 ? (
                        <p className="et-studio-muted">None yet</p>
                    ) : (
                        <ul className="et-studio-stack">
                            {(secrets || []).map((row, i) => (
                                <li key={rowKey(row, i)} className="et-studio-stack__item">
                                    <div className="et-studio-stack__fields">
                                        <div className="et-studio-stack__pair">
                                            <label className="et-studio-field">
                                                <span className="et-studio-field__l">Id</span>
                                                <input
                                                    type="text"
                                                    className="et-studio-input"
                                                    value={row.id || ''}
                                                    onChange={(e) => update(i, 'id', e.target.value)}
                                                    placeholder="kitchen_stash"
                                                />
                                            </label>
                                            <label className="et-studio-field">
                                                <span className="et-studio-field__l">Audiences</span>
                                                <input
                                                    type="text"
                                                    className="et-studio-input"
                                                    value={row.audiences || ''}
                                                    onChange={(e) => update(i, 'audiences', e.target.value)}
                                                    placeholder="Ren Carver, a faction, or world"
                                                />
                                            </label>
                                        </div>
                                        <label className="et-studio-field">
                                            <span className="et-studio-field__l">Body</span>
                                            <textarea
                                                className="et-studio-textarea"
                                                rows={2}
                                                value={row.body || ''}
                                                onChange={(e) => update(i, 'body', e.target.value)}
                                                placeholder="Ren hid the silver cord under the counter."
                                            />
                                        </label>
                                        <label className="et-studio-field">
                                            <span className="et-studio-field__l">Reveal flags</span>
                                            <input
                                                type="text"
                                                className="et-studio-input"
                                                value={row.revealFlags || ''}
                                                onChange={(e) => update(i, 'revealFlags', e.target.value)}
                                                placeholder="optional session flags"
                                            />
                                        </label>
                                    </div>
                                    <GhostButton
                                        type="button"
                                        className="et-icon-action et-icon-action--remove"
                                        onClick={() => remove(i)}
                                        title="Remove secret"
                                        aria-label="Remove secret"
                                    >
                                        <Icons.Trash aria-hidden />
                                    </GhostButton>
                                </li>
                            ))}
                        </ul>
                    )}

                    <GhostButton type="button" className="et-studio-btn et-studio-btn--sm" onClick={addRow}>
                        <Icons.Plus className="et-studio-chip__icon" aria-hidden />
                        Add secret
                    </GhostButton>
                </>
            )}
        </StudioPanelGroup>
    );
}
