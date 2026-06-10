import { useEffect, useRef, useState } from 'react';
import GhostButton from '../../components/ui/GhostButton';
import PrimaryButton from '../../components/ui/PrimaryButton';

export default function TechniqueModal({ apiBase, existing, linkContext, onClose, onCreated }) {
    const base = apiBase.replace(/\/$/, '');
    const isEdit = Boolean(existing?.id);
    const [name, setName] = useState(existing?.name || '');
    const [description, setDescription] = useState(existing?.description || '');
    const [cost, setCost] = useState(existing?.cost || '');
    const [requirements, setRequirements] = useState(existing?.requirements || '');
    const [tags, setTags] = useState((existing?.tags || []).join(', '));
    const [busy, setBusy] = useState(false);
    const [error, setError] = useState('');
    const overlayRef = useRef(null);

    useEffect(() => {
        const onKey = (e) => { if (e.key === 'Escape') onClose?.(); };
        document.addEventListener('keydown', onKey);
        return () => document.removeEventListener('keydown', onKey);
    }, [onClose]);

    const submit = async () => {
        if (!name.trim()) return;
        setBusy(true);
        setError('');
        const tagList = tags.split(',').map((t) => t.trim()).filter(Boolean);
        try {
            let r;
            if (isEdit) {
                r = await fetch(`${base}/api/library/techniques/${encodeURIComponent(existing.id)}`, {
                    method: 'PATCH',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ name, description, cost, requirements, tags: tagList }),
                });
            } else {
                r = await fetch(`${base}/api/library/techniques`, {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ name, description, cost, requirements, tags: tagList }),
                });
            }
            if (!r.ok) {
                setError(await r.text());
                setBusy(false);
                return;
            }
            const created = await r.json();

            // Auto-link if opened from a context
            if (!isEdit && created.id && linkContext) {
                const linkBody = {};
                if (linkContext.worldId) linkBody.world_id = linkContext.worldId;
                if (linkContext.charId) {
                    linkBody.char_id = linkContext.charId;
                    linkBody.char_world = linkContext.worldId;
                }
                if (linkBody.world_id || linkBody.char_id) {
                    await fetch(`${base}/api/library/techniques/${encodeURIComponent(created.id)}/link`, {
                        method: 'POST',
                        headers: { 'Content-Type': 'application/json' },
                        body: JSON.stringify(linkBody),
                    });
                }
            }

            onCreated?.(created);
            onClose?.();
        } catch (e) {
            setError(String(e));
        }
        setBusy(false);
    };

    return (
        <div
            ref={overlayRef}
            className="et-modal-overlay"
            onClick={(e) => { if (e.target === overlayRef.current) onClose?.(); }}
        >
            <div className="et-modal et-modal--wide">
                <div className="et-modal-content">
                    <h3 className="et-modal-title">{isEdit ? 'Edit technique' : 'New technique'}</h3>
                    {error && <div className="et-studio-banner et-studio-banner--err">{error}</div>}
                    
                    <div className="et-modal-grid">
                        <label className="et-modal-field">
                            <span className="et-studio-field__l">Name *</span>
                            <input
                                type="text"
                                className="et-studio-input"
                                value={name}
                                onChange={(e) => setName(e.target.value)}
                                autoFocus
                            />
                        </label>

                        <div className="et-modal-row-split">
                            <label className="et-modal-field">
                                <span className="et-studio-field__l">Cost</span>
                                <input
                                    type="text"
                                    className="et-studio-input"
                                    value={cost}
    placeholder="Cost..."
                                    onChange={(e) => setCost(e.target.value)}
                                />
                            </label>
                            <label className="et-modal-field">
                                <span className="et-studio-field__l">Requirements</span>
                                <input
                                    type="text"
                                    className="et-studio-input"
                                    value={requirements}
                                    onChange={(e) => setRequirements(e.target.value)}
                                />
                            </label>
                        </div>
                    </div>

                    <label className="et-modal-field">
                        <span className="et-studio-field__l">Description *</span>
                        <textarea
                            className="et-studio-textarea"
                            rows={8}
                            value={description}
                            placeholder="Detailed technique description..."
                                onChange={(e) => setDescription(e.target.value)}
                        />
                    </label>
                    
                    <label className="et-modal-field">
                        <span className="et-studio-field__l">Tags (comma-separated)</span>
                        <input
                            type="text"
                            className="et-studio-input"
                            value={tags}
                            placeholder="e.g. offensive, domain"
                            onChange={(e) => setTags(e.target.value)}
                        />
                    </label>
                </div>
                <div className="et-modal-footer">
                    <GhostButton type="button" className="et-studio-btn" onClick={onClose}>
                        Cancel
                    </GhostButton>
                    <PrimaryButton
                        type="button"
                        className="et-studio-btn et-studio-btn--primary"
                        disabled={!name.trim() || busy}
                        onClick={submit}
                    >
                        {busy ? 'Saving…' : isEdit ? 'Save changes' : 'Create technique'}
                    </PrimaryButton>
                </div>
            </div>
        </div>
    );
}
