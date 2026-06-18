import { useCallback, useEffect, useRef, useState } from 'react';
import GhostButton from '../../components/ui/GhostButton';
import PrimaryButton from '../../components/ui/PrimaryButton';
import { Icons } from '../../components/ui/Icons';
import EditingContextSelect from './EditingContextSelect';
import StudioBanner from './StudioBanner';
import NarrativeSeed from './NarrativeSeed';

function attrsFromObject(obj) {
    if (!obj || typeof obj !== 'object' || Array.isArray(obj)) {
        return [{ key: '', value: '' }];
    }
    const entries = Object.entries(obj);
    if (!entries.length) return [{ key: '', value: '' }];
    return entries.map(([key, value]) => ({ key, value: String(value ?? '') }));
}

function attrsToObject(rows) {
    const out = {};
    for (const { key, value } of rows) {
        const k = key.trim();
        if (!k) continue;
        out[k] = value.trim();
    }
    return out;
}

function toDisplayUrl(apiBase, raw) {
    if (!raw) return '';
    if (raw.startsWith('blob:') || raw.startsWith('http') || raw.startsWith('data:')) return raw;
    const path = raw.startsWith('/') ? raw : `/${raw}`;
    return `${apiBase.replace(/\/$/, '')}${path}`;
}

function libraryItemFields(existing) {
    return {
        name: existing?.name || '',
        description: existing?.description || '',
        prompt_blurb: existing?.prompt_blurb || '',
        slot: existing?.slot || '',
        effects: existing?.effects || '',
        tags: Array.isArray(existing?.tags) ? [...existing.tags] : [],
        attributes: existing?.attributes && typeof existing.attributes === 'object'
            ? { ...existing.attributes }
            : {},
        stackable: existing?.stackable !== false,
        default_qty: existing?.default_qty ?? 1,
    };
}

function diffItemPatch(library, form) {
    const patch = {};
    const scalarKeys = ['description', 'prompt_blurb', 'slot', 'effects'];
    for (const key of scalarKeys) {
        if (String(form[key] ?? '') !== String(library[key] ?? '')) {
            patch[key] = form[key];
        }
    }
    const libTags = library.tags || [];
    const formTags = form.tags || [];
    if (JSON.stringify(libTags) !== JSON.stringify(formTags)) {
        patch.tags = formTags;
    }
    if (JSON.stringify(form.attributes || {}) !== JSON.stringify(library.attributes || {})) {
        patch.attributes = form.attributes || {};
    }
    if (Boolean(form.stackable) !== Boolean(library.stackable)) {
        patch.stackable = form.stackable;
    }
    if (Number(form.default_qty) !== Number(library.default_qty)) {
        patch.default_qty = form.default_qty;
    }
    return patch;
}

export default function ItemModal({ apiBase, existing, linkContext, allWorlds = [], onClose, onCreated }) {
    const base = apiBase.replace(/\/$/, '');
    const isEdit = Boolean(existing?.id);
    const libraryBase = useRef(libraryItemFields(existing));
    const [editingContext, setEditingContext] = useState(
        () => String(linkContext?.worldId || 'standalone').trim().toLowerCase() || 'standalone',
    );
    const isWorldContext = isEdit && editingContext !== 'standalone';
    const [name, setName] = useState(existing?.name || '');
    const [description, setDescription] = useState(existing?.description || '');
    const [promptBlurb, setPromptBlurb] = useState(existing?.prompt_blurb || '');
    const [slot, setSlot] = useState(existing?.slot || '');
    const [effects, setEffects] = useState(existing?.effects || '');
    const [tags, setTags] = useState((existing?.tags || []).join(', '));
    const [attrRows, setAttrRows] = useState(() => attrsFromObject(existing?.attributes));
    const [stackable, setStackable] = useState(existing?.stackable !== false);
    const [defaultCount, setDefaultCount] = useState(String(existing?.default_qty ?? 1));
    const [imageUrl, setImageUrl] = useState(existing?.image || '');
    const [previewSrc, setPreviewSrc] = useState('');
    const [iconBusy, setIconBusy] = useState(false);
    const [iconError, setIconError] = useState('');
    const [busy, setBusy] = useState(false);
    const [error, setError] = useState('');
    const [seed, setSeed] = useState('');
    const [architectBusy, setArchitectBusy] = useState(false);
    const [architectErr, setArchitectErr] = useState('');
    const [architectBanner, setArchitectBanner] = useState('');
    const overlayRef = useRef(null);
    const pendingIconRef = useRef(null);
    const blobUrlRef = useRef(null);

    const applyFormFields = useCallback((fields) => {
        setName(fields.name || '');
        setDescription(fields.description || '');
        setPromptBlurb(fields.prompt_blurb || '');
        setSlot(fields.slot || '');
        setEffects(fields.effects || '');
        setTags((fields.tags || []).join(', '));
        setAttrRows(attrsFromObject(fields.attributes));
        setStackable(fields.stackable !== false);
        setDefaultCount(String(fields.default_qty ?? 1));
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
            const patch = data?.item_patches?.[existing.id] || {};
            applyFormFields({
                name: lib.name,
                description: patch.description ?? lib.description,
                prompt_blurb: patch.prompt_blurb ?? lib.prompt_blurb,
                slot: patch.slot ?? lib.slot,
                effects: patch.effects ?? lib.effects,
                tags: patch.tags ?? lib.tags,
                attributes: patch.attributes ?? lib.attributes,
                stackable: patch.stackable ?? lib.stackable,
                default_qty: patch.default_qty ?? lib.default_qty,
            });
        } catch {
            applyFormFields(lib);
        }
    }, [applyFormFields, base, existing?.id, isEdit]);

    useEffect(() => {
        void loadContextFields(editingContext);
    }, [editingContext, loadContextFields]);

    useEffect(() => {
        const onKey = (e) => { if (e.key === 'Escape') onClose?.(); };
        document.addEventListener('keydown', onKey);
        return () => document.removeEventListener('keydown', onKey);
    }, [onClose]);

    useEffect(() => {
        if (existing?.image) {
            const busted = existing.image.includes('?')
                ? existing.image
                : `${existing.image}?t=${Date.now()}`;
            setPreviewSrc(toDisplayUrl(base, busted));
            setImageUrl(existing.image);
        } else {
            setPreviewSrc('');
            setImageUrl('');
        }
        pendingIconRef.current = null;
        return () => {
            if (blobUrlRef.current) {
                URL.revokeObjectURL(blobUrlRef.current);
                blobUrlRef.current = null;
            }
        };
    }, [base, existing?.id, existing?.image]);

    const uploadIcon = async (itemId, file) => {
        const fd = new FormData();
        fd.append('file', file);
        const r = await fetch(`${base}/api/library/items/${encodeURIComponent(itemId)}/icon`, {
            method: 'POST',
            body: fd,
        });
        if (!r.ok) throw new Error(await r.text());
        const data = await r.json();
        const path = data.image || '';
        const busted = path.includes('?') ? `${path}&t=${Date.now()}` : `${path}?t=${Date.now()}`;
        return busted;
    };

    const handleIconChange = async (e) => {
        const file = e.target.files?.[0];
        e.target.value = '';
        if (!file) return;
        setIconError('');
        pendingIconRef.current = file;
        if (blobUrlRef.current) {
            URL.revokeObjectURL(blobUrlRef.current);
        }
        const blob = URL.createObjectURL(file);
        blobUrlRef.current = blob;
        setPreviewSrc(blob);

        if (!isEdit || !existing?.id) return;

        setIconBusy(true);
        try {
            const busted = await uploadIcon(existing.id, file);
            if (blobUrlRef.current) {
                URL.revokeObjectURL(blobUrlRef.current);
                blobUrlRef.current = null;
            }
            pendingIconRef.current = null;
            setImageUrl(busted);
            setPreviewSrc(toDisplayUrl(base, busted));
        } catch (err) {
            setIconError(String(err.message || err));
        }
        setIconBusy(false);
    };

    const handleContextChange = (ctx) => {
        setEditingContext(ctx);
    };

    const mergeArchitect = (data) => {
        if (!data || typeof data !== 'object') return;
        if (!isWorldContext && data.name?.trim()) setName(String(data.name).trim());
        if (data.description?.trim()) setDescription(String(data.description).trim());
        if (data.prompt_blurb?.trim()) setPromptBlurb(String(data.prompt_blurb).trim());
        if (data.slot?.trim()) setSlot(String(data.slot).trim());
        if (data.effects?.trim()) setEffects(String(data.effects).trim());
        if (Array.isArray(data.tags) && data.tags.length) {
            setTags(data.tags.map((t) => String(t).trim()).filter(Boolean).join(', '));
        }
    };

    const runArchitect = async () => {
        const prose = seed.trim() || description.trim();
        if (!prose) {
            setArchitectErr('Paste item prose in the seed box or fill Description first.');
            return;
        }
        setArchitectErr('');
        setArchitectBanner('');
        setArchitectBusy(true);
        try {
            const res = await fetch(`${base}/api/studio/analyst/item`, {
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
            const filled = ['name', 'description', 'prompt_blurb', 'slot', 'effects'].filter(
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
        const count = Math.max(1, parseInt(defaultCount, 10) || 1);
        try {
            if (isWorldContext) {
                const patch = diffItemPatch(libraryBase.current, {
                    description,
                    prompt_blurb: promptBlurb,
                    slot,
                    effects,
                    tags: tagList,
                    attributes: attrsToObject(attrRows),
                    stackable,
                    default_qty: count,
                });
                const r = await fetch(`${base}/api/studio/world/item-patches`, {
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
            const payload = {
                name,
                description,
                prompt_blurb: promptBlurb,
                slot,
                effects,
                tags: tagList,
                attributes: attrsToObject(attrRows),
                stackable,
                default_qty: count,
            };
            if (isEdit) {
                r = await fetch(`${base}/api/library/items/${encodeURIComponent(existing.id)}`, {
                    method: 'PATCH',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify(payload),
                });
            } else {
                r = await fetch(`${base}/api/library/items`, {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify(payload),
                });
            }
            if (!r.ok) {
                setError(await r.text());
                setBusy(false);
                return;
            }
            const created = await r.json();
            const itemId = created.id;

            const pendingFile = pendingIconRef.current;
            if (pendingFile && itemId) {
                const busted = await uploadIcon(itemId, pendingFile);
                if (blobUrlRef.current) {
                    URL.revokeObjectURL(blobUrlRef.current);
                    blobUrlRef.current = null;
                }
                pendingIconRef.current = null;
                setImageUrl(busted);
                setPreviewSrc(toDisplayUrl(base, busted));
            }

            if (!isEdit && itemId && linkContext) {
                const linkBody = {};
                if (linkContext.worldId) linkBody.world_id = linkContext.worldId;
                if (linkContext.charId) {
                    linkBody.char_id = linkContext.charId;
                    linkBody.char_world = linkContext.worldId;
                }
                if (linkBody.world_id || linkBody.char_id) {
                    await fetch(`${base}/api/library/items/${encodeURIComponent(itemId)}/link`, {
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
                    <h3 className="et-modal-title">{isEdit ? 'Edit item' : 'New item'}</h3>
                    {isEdit ? (
                        <div className="et-studio-context-head">
                            <EditingContextSelect
                                value={editingContext}
                                onChange={setEditingContext}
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
                        label="Item prose"
                        value={seed}
                        onChange={setSeed}
                        onRunArchitect={runArchitect}
                        architectBusy={architectBusy}
                        canRunArchitect={Boolean(seed.trim() || description.trim())}
                        placeholder="Paste item lore, gear notes, or a wiki excerpt…"
                        hint="Paste a description of the item, run Architect, then review the fields below and save."
                        blockedHint="Enter prose in the seed box or fill Description, then run Architect."
                    >
                        {architectBanner ? <StudioBanner variant="ok">{architectBanner}</StudioBanner> : null}
                        {architectErr ? <StudioBanner variant="err">{architectErr}</StudioBanner> : null}
                    </NarrativeSeed>

                    <div className="et-modal-grid">
                        <label className="et-modal-field">
                            <span className="et-studio-field__l">Name</span>
                            <input
                                type="text"
                                className="et-studio-input"
                                value={name}
                                onChange={(e) => setName(e.target.value)}
                                disabled={isWorldContext}
                                autoFocus={!isWorldContext}
                            />
                        </label>
                        <label className="et-modal-field">
                            <span className="et-studio-field__l">Slot</span>
                            <input
                                type="text"
                                className="et-studio-input"
                                value={slot}
                                placeholder="weapon"
                                onChange={(e) => setSlot(e.target.value)}
                            />
                        </label>
                    </div>

                    <label className="et-modal-field">
                        <span className="et-studio-field__l">AI hint</span>
                        <textarea
                            className="et-studio-textarea"
                            rows={2}
                            value={promptBlurb}
                            onChange={(e) => setPromptBlurb(e.target.value)}
                        />
                    </label>

                    <label className="et-modal-field">
                        <span className="et-studio-field__l">Description</span>
                        <textarea
                            className="et-studio-textarea"
                            rows={4}
                            value={description}
                            onChange={(e) => setDescription(e.target.value)}
                        />
                    </label>

                    <label className="et-modal-field">
                        <span className="et-studio-field__l">Effects</span>
                        <textarea
                            className="et-studio-textarea"
                            rows={2}
                            value={effects}
                            onChange={(e) => setEffects(e.target.value)}
                        />
                    </label>

                    <div className="et-modal-field">
                        <span className="et-studio-field__l">Attributes</span>
                        <ul className="et-attr-rows">
                            {attrRows.map((row, idx) => (
                                <li key={idx} className="et-attr-row">
                                    <input
                                        type="text"
                                        className="et-studio-input"
                                        placeholder="Name"
                                        value={row.key}
                                        onChange={(e) => {
                                            const next = [...attrRows];
                                            next[idx] = { ...next[idx], key: e.target.value };
                                            setAttrRows(next);
                                        }}
                                    />
                                    <input
                                        type="text"
                                        className="et-studio-input"
                                        placeholder="Value"
                                        value={row.value}
                                        onChange={(e) => {
                                            const next = [...attrRows];
                                            next[idx] = { ...next[idx], value: e.target.value };
                                            setAttrRows(next);
                                        }}
                                    />
                                    <GhostButton
                                        type="button"
                                        className="et-icon-action et-icon-action--remove"
                                        title="Remove attribute"
                                        aria-label="Remove attribute"
                                        onClick={() => setAttrRows((rows) => rows.filter((_, i) => i !== idx))}
                                    >
                                        <Icons.Trash aria-hidden />
                                    </GhostButton>
                                </li>
                            ))}
                        </ul>
                        <GhostButton
                            type="button"
                            className="et-studio-btn et-studio-btn--sm"
                            onClick={() => setAttrRows((rows) => [...rows, { key: '', value: '' }])}
                        >
                            Add attribute
                        </GhostButton>
                    </div>

                    <div className="et-modal-row-split">
                        <label className="et-modal-field">
                            <span className="et-studio-field__l">Tags</span>
                            <input
                                type="text"
                                className="et-studio-input"
                                value={tags}
                                placeholder="cursed, weapon"
                                onChange={(e) => setTags(e.target.value)}
                            />
                        </label>
                        <label className="et-modal-field">
                            <span className="et-studio-field__l">Starting count</span>
                            <input
                                type="number"
                                min={1}
                                className="et-studio-input"
                                value={defaultCount}
                                onChange={(e) => setDefaultCount(e.target.value)}
                            />
                        </label>
                    </div>

                    <label className="et-studio-check-inline">
                        <input
                            type="checkbox"
                            checked={stackable}
                            onChange={(e) => setStackable(e.target.checked)}
                        />
                        <span className="et-studio-field__l">Stackable</span>
                    </label>

                    <div className="et-modal-field et-item-icon-field">
                        <span className="et-studio-field__l">Icon</span>
                        <input
                            type="file"
                            accept="image/*"
                            className="et-studio-input"
                            disabled={iconBusy || isWorldContext}
                            onChange={handleIconChange}
                        />
                        {iconError ? (
                            <div className="et-studio-banner et-studio-banner--err">{iconError}</div>
                        ) : null}
                        {previewSrc ? (
                            <img
                                src={previewSrc}
                                alt=""
                                className="et-item-modal-preview"
                            />
                        ) : null}
                        {iconBusy ? (
                            <span className="et-studio-muted">Uploading…</span>
                        ) : null}
                    </div>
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
                        {busy ? 'Saving…' : isWorldContext ? 'Save world override' : isEdit ? 'Save' : 'Create'}
                    </PrimaryButton>
                </div>
            </div>
        </div>
    );
}
