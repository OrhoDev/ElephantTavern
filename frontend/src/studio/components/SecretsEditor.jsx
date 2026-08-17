import { useRef } from 'react';
import GhostButton from '../../components/ui/GhostButton';
import { Icons } from '../../components/ui/Icons';
import StudioPanelGroup from './StudioPanelGroup';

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

function rowKey(row, index) {
    return String(row?._clientId || row?.id || `secret-${index}`);
}

export default function SecretsEditor({ secrets, onChange }) {
    const nextClientId = useRef(0);

    const addRow = () => {
        nextClientId.current += 1;
        onChange([...(secrets || []), emptySecretRow(`secret-${nextClientId.current}`)]);
    };
    const update = (i, field, value) => {
        const next = (secrets || []).map((row, j) => (j === i ? { ...row, [field]: value } : row));
        onChange(next);
    };
    const remove = (i) => onChange((secrets || []).filter((_, j) => j !== i));

    return (
        <StudioPanelGroup
            title="Secrets"
            hint="Private facts. Audiences are roster names or keys. Injected into NPC intent only."
            defaultOpen={false}
            trail={secrets?.length ? String(secrets.length) : null}
        >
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
                                            placeholder="Kim Pine, world"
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
                                        placeholder="Kim hid Scott's bass in the kitchen."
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
        </StudioPanelGroup>
    );
}
