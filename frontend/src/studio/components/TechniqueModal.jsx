import { useCallback, useEffect, useRef, useState } from 'react';
import GhostButton from '../../components/ui/GhostButton';
import PrimaryButton from '../../components/ui/PrimaryButton';
import EditingContextSelect from './EditingContextSelect';
import StudioBanner from './StudioBanner';
import NarrativeSeed from './NarrativeSeed';

function libraryTechniqueFields(existing) {
    return {
        name: existing?.name || '',
        description: existing?.description || '',
        cost: existing?.cost || '',
        requirements: existing?.requirements || '',
        tags: Array.isArray(existing?.tags) ? [...existing.tags] : [],
    };
}

function diffTechniquePatch(library, form) {
    const patch = {};
    const keys = ['description', 'cost', 'requirements'];
    for (const key of keys) {
        if (String(form[key] ?? '') !== String(library[key] ?? '')) {
            patch[key] = form[key];
        }
    }
    const libTags = library.tags || [];
    const formTags = form.tags || [];
    if (JSON.stringify(libTags) !== JSON.stringify(formTags)) {
        patch.tags = formTags;
    }
    return patch;
}

export default function TechniqueModal({
    apiBase,
    existing,
    linkContext,
    allWorlds = [],
    onClose,
    onCreated,
}) {
    const base = apiBase.replace(/\/$/, '');
    const isEdit = Boolean(existing?.id);
    const libraryBase = useRef(libraryTechniqueFields(existing));
    const [editingContext, setEditingContext] = useState(
        () => String(linkContext?.worldId || 'standalone').trim().toLowerCase() || 'standalone',
    );
    const isWorldContext = isEdit && editingContext !== 'standalone';
    const [name, setName] = useState(existing?.name || '');
    const [description, setDescription] = useState(existing?.description || '');
    const [cost, setCost] = useState(existing?.cost || '');
    const [requirements, setRequirements] = useState(existing?.requirements || '');
    const [tags, setTags] = useState((existing?.tags || []).join(', '));
    const [busy, setBusy] = useState(false);
    const [error, setError] = useState('');
    const [seed, setSeed] = useState('');
    const [architectBusy, setArchitectBusy] = useState(false);
    const [architectErr, setArchitectErr] = useState('');
    const [architectBanner, setArchitectBanner] = useState('');
    const overlayRef = useRef(null);

    const applyFormFields = useCallback((fields) => {
        setName(fields.name || '');
        setDescription(fields.description || '');
        setCost(fields.cost || '');
        setRequirements(fields.requirements || '');
        setTags((fields.tags || []).join(', '));
    }, []);

    const loadContextFields = useCallback(async (ctx) => {
        const ec = String(ctx || 'standalone').trim().toLowerCase() || 'standalone';
        const lib = libraryBase.current;
        if (!isEdit || ec === 'standalone') {
            applyFormFields(lib);
            return;
        }
        try {
            const r = await fetch(`${base}/api/studio/world/${encodeURIComponent(ec)}`);
            if (!r.ok) {
                applyFormFields(lib);
                return;
            }
            const data = await r.json();
            const patch = data?.technique_patches?.[existing.id] || {};
            applyFormFields({
                name: lib.name,
                description: patch.description ?? lib.description,
                cost: patch.cost ?? lib.cost,
                requirements: patch.requirements ?? lib.requirements,
                tags: patch.tags ?? lib.tags,
            });
        } catch {
            applyFormFields(lib);
        }
    }, [applyFormFields, base, existing?.id, isEdit]);

    useEffect(() => {
        const onKey = (e) => { if (e.key === 'Escape') onClose?.(); };
        document.addEventListener('keydown', onKey);
        return () => document.removeEventListener('keydown', onKey);
    }, [onClose]);

    useEffect(() => {
        void loadContextFields(editingContext);
    }, [editingContext, loadContextFields]);

    const handleContextChange = (ctx) => {
        setEditingContext(ctx);
    };

    const mergeArchitect = (data) => {
        if (!data || typeof data !== 'object') return;
        if (!isWorldContext && data.name?.trim()) setName(String(data.name).trim());
        if (data.description?.trim()) setDescription(String(data.description).trim());
        if (data.cost?.trim()) setCost(String(data.cost).trim());
        if (data.requirements?.trim()) setRequirements(String(data.requirements).trim());
        if (Array.isArray(data.tags) && data.tags.length) {
            setTags(data.tags.map((t) => String(t).trim()).filter(Boolean).join(', '));
        }
    };

    const runArchitect = async () => {
        const prose = seed.trim() || description.trim();
        if (!prose) {
            setArchitectErr('Paste technique prose in the seed box or fill Description first.');
            return;
        }
        setArchitectErr('');
        setArchitectBanner('');
        setArchitectBusy(true);
        try {
            const res = await fetch(`${base}/api/studio/analyst/technique`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ description: prose }),
            });
            if (!res.ok) {
                setArchitectErr((await res.text()) || 'Architect failed');
                return;
            }
            const data = await res.json();
            mergeArchitect(data);
            const filled = ['name', 'description', 'cost', 'requirements'].filter(
                (k) => data?.[k] && String(data[k]).trim(),
            );
            setArchitectBanner(
                filled.length
                    ? `Architect filled ${filled.join(', ')}. Review below and save.`
                    : 'Architect returned no fields. Try a longer description or check your API key.',
            );
            setTimeout(() => setArchitectBanner(''), 5000);
        } catch (e) {
            setArchitectErr(String(e));
        } finally {
            setArchitectBusy(false);
        }
    };

    const submit = async () => {
        if (!name.trim()) return;
        setBusy(true);
        setError('');
        const tagList = tags.split(',').map((t) => t.trim()).filter(Boolean);
        try {
            if (isWorldContext) {
                const patch = diffTechniquePatch(libraryBase.current, {
                    description,
                    cost,
                    requirements,
                    tags: tagList,
                });
                const r = await fetch(`${base}/api/studio/world/technique-patches`, {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({
                        world_id: editingContext,
                        patches: { [existing.id]: patch },
                    }),
                });
                if (!r.ok) {
                    setError(await r.text());
                    setBusy(false);
                    return;
                }
                onCreated?.({ id: existing.id, world_patch: true });
                onClose?.();
                setBusy(false);
                return;
            }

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
                    {isEdit ? (
                        <div className="et-studio-context-head">
                            <EditingContextSelect
                                value={editingContext}
                                onChange={handleContextChange}
                                allWorlds={allWorlds}
                                className="et-modal-field"
                            />
                            {isWorldContext ? (
                                <StudioBanner variant="info" className="et-studio-context-hint">
                                    World overrides — global library card unchanged.
                                </StudioBanner>
                            ) : null}
                        </div>
                    ) : null}
                    {error && <div className="et-studio-banner et-studio-banner--err">{error}</div>}

                    <NarrativeSeed
                        label="Technique prose"
                        value={seed}
                        onChange={setSeed}
                        onRunArchitect={runArchitect}
                        architectBusy={architectBusy}
                        canRunArchitect={Boolean(seed.trim() || description.trim())}
                        placeholder="Paste ability lore, combat notes, or a wiki excerpt…"
                        hint="Paste a description of the technique, run Architect, then review the fields below and save."
                        blockedHint="Enter prose in the seed box or fill Description, then run Architect."
                    >
                        {architectBanner ? <StudioBanner variant="ok">{architectBanner}</StudioBanner> : null}
                        {architectErr ? <StudioBanner variant="err">{architectErr}</StudioBanner> : null}
                    </NarrativeSeed>

                    <div className="et-modal-grid">
                        <label className="et-modal-field">
                            <span className="et-studio-field__l">Name *</span>
                            <input
                                type="text"
                                className="et-studio-input"
                                value={name}
                                onChange={(e) => setName(e.target.value)}
                                disabled={isWorldContext}
                                autoFocus={!isWorldContext}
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
                        {busy ? 'Saving…' : isWorldContext ? 'Save world override' : isEdit ? 'Save changes' : 'Create technique'}
                    </PrimaryButton>
                </div>
            </div>
        </div>
    );
}
