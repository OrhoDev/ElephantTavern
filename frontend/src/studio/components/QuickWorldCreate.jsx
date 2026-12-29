import { useEffect, useState } from 'react';
import GhostButton from '../../components/ui/GhostButton';
import PrimaryButton from '../../components/ui/PrimaryButton';
import { FieldLabel } from './StudioHint';

function worldSlug(raw) {
    return String(raw || '')
        .trim()
        .toLowerCase()
        .replace(/\s+/g, '_')
        .replace(/[^a-z0-9_]/g, '')
        .slice(0, 64);
}

export default function QuickWorldCreate({
    apiBase,
    onCreated,
    onDeploy,
    onMore,
    onCancel,
    onDirtyChange,
}) {
    const [name, setName] = useState('');
    const [setting, setSetting] = useState('');
    const [busy, setBusy] = useState(false);
    const [error, setError] = useState('');
    const [created, setCreated] = useState(null);
    const dirty = !created && Boolean(name.trim() || setting.trim());
    useEffect(() => {
        onDirtyChange?.(dirty);
    }, [dirty, onDirtyChange]);

    const save = async () => {
        const display = name.trim();
        const slug = worldSlug(display);
        if (!display || !slug || busy) return;
        setBusy(true);
        setError('');
        try {
            const res = await fetch(`${apiBase.replace(/\/$/, '')}/api/authoring/create-world`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({
                    world_slug: slug,
                    display_name: display,
                    setting_blob: setting.trim(),
                    system_directive: setting.trim(),
                }),
            });
            if (!res.ok) {
                setError((await res.text()) || 'Could not create world');
                return;
            }
            const info = { id: slug, name: display };
            setCreated(info);
            onCreated?.(info);
        } catch (err) {
            setError(String(err?.message || err));
        } finally {
            setBusy(false);
        }
    };

    return (
        <div className="et-studio-editor">
            <div className="et-studio-editor__head">
                <h2 className="et-studio-h2">{created ? created.name : 'New world'}</h2>
            </div>
            <div className="et-studio-editor__col et-studio-editor__col--fields">
                {created ? null : (
                    <>
                        <label className="et-studio-field">
                            <FieldLabel required>Name</FieldLabel>
                            <input
                                className="et-studio-input"
                                value={name}
                                onChange={(e) => setName(e.target.value)}
                                autoFocus
                            />
                        </label>
                        <label className="et-studio-field">
                            <FieldLabel>Setting</FieldLabel>
                            <textarea
                                className="et-studio-textarea"
                                rows={6}
                                value={setting}
                                onChange={(e) => setSetting(e.target.value)}
                            />
                        </label>
                    </>
                )}
                {error ? <div className="et-studio-banner et-studio-banner--err">{error}</div> : null}
                <div className="et-studio-editor__head-actions">
                    {created ? (
                        <>
                            <PrimaryButton
                                type="button"
                                className="et-studio-btn et-studio-btn--primary"
                                onClick={() => onDeploy?.(created)}
                            >
                                Deploy
                            </PrimaryButton>
                            <GhostButton type="button" className="et-studio-btn" onClick={() => onMore?.(created)}>
                                More
                            </GhostButton>
                        </>
                    ) : (
                        <>
                            <PrimaryButton
                                type="button"
                                className="et-studio-btn et-studio-btn--primary"
                                disabled={!worldSlug(name) || busy}
                                onClick={() => { void save(); }}
                            >
                                {busy ? 'Saving…' : 'Save'}
                            </PrimaryButton>
                            <GhostButton type="button" className="et-studio-btn" onClick={onCancel}>
                                Cancel
                            </GhostButton>
                        </>
                    )}
                </div>
            </div>
        </div>
    );
}
