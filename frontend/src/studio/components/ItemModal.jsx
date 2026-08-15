import { useCallback, useEffect, useRef, useState } from 'react';
import GhostButton from '../../components/ui/GhostButton';
import PrimaryButton from '../../components/ui/PrimaryButton';
import EtInlineSpinner from '../../components/ui/EtInlineSpinner';
import useBackdropClose from '../../hooks/useBackdropClose';
import CraftEntityHeader from './CraftEntityHeader';
import EditingContextSelect from './EditingContextSelect';
import StudioBanner from './StudioBanner';
import StudioTagsField from './StudioTagsField';
import StudioSuggestInput from './StudioSuggestInput';

const SLOT_SUGGESTIONS = [
    'weapon', 'armor', 'accessory', 'consumable', 'key', 'misc', 'tool', 'material',
];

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
        icon_name: existing?.icon_name || '',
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
    if (String(form.icon_name || '') !== String(library.icon_name || '')) {
        patch.icon_name = form.icon_name || '';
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
    const [stackable, setStackable] = useState(existing?.stackable !== false);
    const [defaultCount, setDefaultCount] = useState(String(existing?.default_qty ?? 1));
    const [imageUrl, setImageUrl] = useState(existing?.image || '');
    const [iconName, setIconName] = useState(existing?.icon_name || '');
    const [previewSrc, setPreviewSrc] = useState('');
    const [iconBusy, setIconBusy] = useState(false);
    const [iconError, setIconError] = useState('');
    const [busy, setBusy] = useState(false);
    const [error, setError] = useState('');
    const [seed, setSeed] = useState('');
    const [aiMode, setAiMode] = useState(false);
    const [architectBusy, setArchitectBusy] = useState(false);
    const [architectErr, setArchitectErr] = useState('');
    const [architectBanner, setArchitectBanner] = useState('');
    const [tagSuggestions, setTagSuggestions] = useState([]);
    const [slotSuggestions, setSlotSuggestions] = useState(SLOT_SUGGESTIONS);
    const { ref: overlayRef, onMouseDown: onOverlayMouseDown, onClick: onOverlayClick } =
        useBackdropClose(onClose);
    const pendingIconRef = useRef(null);
    const blobUrlRef = useRef(null);
    // Preserved for backwards compat — attributes are not authored in UI (unused at runtime).
    const attributesRef = useRef(
        existing?.attributes && typeof existing.attributes === 'object' ? { ...existing.attributes } : {},
    );

    const applyFormFields = useCallback((fields) => {
        setName(fields.name || '');
        setDescription(fields.description || '');
        setPromptBlurb(fields.prompt_blurb || '');
        setSlot(fields.slot || '');
        setEffects(fields.effects || '');
        setTags((fields.tags || []).join(', '));
        attributesRef.current = fields.attributes && typeof fields.attributes === 'object'
            ? { ...fields.attributes }
            : {};
        setStackable(fields.stackable !== false);
        setDefaultCount(String(fields.default_qty ?? 1));
        setIconName(fields.icon_name || '');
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
                icon_name: lib.icon_name || '',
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
        setIconName(existing?.icon_name || '');
        pendingIconRef.current = null;
        return () => {
            if (blobUrlRef.current) {
                URL.revokeObjectURL(blobUrlRef.current);
                blobUrlRef.current = null;
            }
        };
    }, [base, existing?.id, existing?.image]);

    useEffect(() => {
        let cancelled = false;
        (async () => {
            try {
                const r = await fetch(`${base}/api/library/items`);
                if (!r.ok || cancelled) return;
                const items = await r.json();
                const tags = [];
                const slots = [...SLOT_SUGGESTIONS];
                for (const it of Array.isArray(items) ? items : []) {
                    if (it?.slot) slots.push(String(it.slot));
                    for (const tag of it?.tags || []) {
                        if (tag) tags.push(String(tag));
                    }
                }
                if (!cancelled) {
                    setTagSuggestions([...new Set(tags.map((t) => t.trim()).filter(Boolean))]);
                    setSlotSuggestions([...new Set(slots.map((t) => t.trim()).filter(Boolean))]);
                }
            } catch { /* */ }
        })();
        return () => { cancelled = true; };
    }, [base]);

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

    const handleIconFile = async (file) => {
        if (!file) return;
        setIconError('');
        setIconName('');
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
            // Persist glyph clear when switching to a real image.
            await fetch(`${base}/api/library/items/${encodeURIComponent(existing.id)}`, {
                method: 'PATCH',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ icon_name: '' }),
            });
        } catch (err) {
            setIconError(String(err.message || err));
        }
        setIconBusy(false);
    };

    const handlePickLibraryIcon = async (id) => {
        setIconError('');
        pendingIconRef.current = null;
        if (blobUrlRef.current) {
            URL.revokeObjectURL(blobUrlRef.current);
            blobUrlRef.current = null;
        }
        setIconName(id);
        setImageUrl('');
        setPreviewSrc('');
        if (!isEdit || !existing?.id) return;
        setIconBusy(true);
        try {
            await fetch(`${base}/api/library/items/${encodeURIComponent(existing.id)}`, {
                method: 'PATCH',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ icon_name: id }),
            });
        } catch (err) {
            setIconError(String(err.message || err));
        }
        setIconBusy(false);
    };

    const handleClearArt = async () => {
        pendingIconRef.current = null;
        if (blobUrlRef.current) {
            URL.revokeObjectURL(blobUrlRef.current);
            blobUrlRef.current = null;
        }
        setIconName('');
        setImageUrl('');
        setPreviewSrc('');
        if (!isEdit || !existing?.id) return;
        try {
            await fetch(`${base}/api/library/items/${encodeURIComponent(existing.id)}`, {
                method: 'PATCH',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ icon_name: '' }),
            });
        } catch { /* */ }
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
        const prose = seed.trim();
        if (!prose) {
            setArchitectErr('Paste notes first.');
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
                setArchitectErr((await res.text()) || 'Generation failed');
                return;
            }
            const data = await res.json();
            mergeArchitect(data);
            setAiMode(false);
            const filled = ['name', 'description', 'prompt_blurb', 'slot', 'effects', 'tags'].filter(
                (k) => data?.[k] && (Array.isArray(data[k]) ? data[k].length : String(data[k]).trim()),
            );
            setArchitectBanner(
                filled.length
                    ? `Filled ${filled.join(', ')}.`
                    : 'Nothing generated — try longer notes.',
            );
            setTimeout(() => setArchitectBanner(''), 4000);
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
                    attributes: attributesRef.current,
                    stackable,
                    default_qty: count,
                    icon_name: iconName,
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
                attributes: attributesRef.current,
                stackable,
                default_qty: count,
                icon_name: iconName,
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
            onMouseDown={onOverlayMouseDown}
            onClick={onOverlayClick}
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
                        </div>
                    ) : null}
                    {error && <div className="et-studio-banner et-studio-banner--err">{error}</div>}

                    <CraftEntityHeader
                        kind="item"
                        title={name}
                        description={description || promptBlurb}
                        facts={[
                            { label: 'Slot', value: slot },
                            { label: 'Effects', value: effects },
                            { label: 'Tags', value: tags },
                        ]}
                        imageSrc={previewSrc || toDisplayUrl(base, imageUrl)}
                        iconName={iconName}
                        busy={iconBusy}
                        onPickFile={handleIconFile}
                        onPickIcon={handlePickLibraryIcon}
                        onClearArt={handleClearArt}
                    />
                    {iconError ? (
                        <div className="et-studio-banner et-studio-banner--err">{iconError}</div>
                    ) : null}

                    <label className="et-modal-field">
                        <span className="et-studio-field__l">Name:</span>
                        <input
                            type="text"
                            className="et-studio-input"
                            value={name}
                            onChange={(e) => setName(e.target.value)}
                            disabled={isWorldContext}
                            autoFocus={!isWorldContext}
                        />
                    </label>

                    <div className="et-mech-flat">
                        <div className="et-mech-flat__row">
                            <span className="et-mech-flat__label">Slot:</span>
                            <StudioSuggestInput
                                value={slot}
                                onChange={setSlot}
                                suggestions={slotSuggestions}
                                placeholder="weapon"
                                aria-label="Slot"
                            />
                        </div>
                        <div className="et-mech-flat__row">
                            <span className="et-mech-flat__label">Tags:</span>
                            <StudioTagsField
                                value={tags}
                                onChange={setTags}
                                suggestions={tagSuggestions}
                                placeholder="cursed, weapon…"
                            />
                        </div>
                        <div className="et-mech-flat__row">
                            <span className="et-mech-flat__label">Count:</span>
                            <input
                                type="number"
                                min={1}
                                className="et-studio-input et-mech-flat__num"
                                value={defaultCount}
                                onChange={(e) => setDefaultCount(e.target.value)}
                                aria-label="Starting count"
                            />
                            <label className="et-studio-check-inline">
                                <input
                                    type="checkbox"
                                    checked={stackable}
                                    onChange={(e) => setStackable(e.target.checked)}
                                />
                                <span>Stackable</span>
                            </label>
                        </div>
                    </div>

                    <label className="et-modal-field">
                        <span className="et-studio-field__l">Narrator hint:</span>
                        <textarea
                            className="et-studio-textarea"
                            rows={2}
                            value={promptBlurb}
                            placeholder="Short line when this item is carried"
                            onChange={(e) => setPromptBlurb(e.target.value)}
                        />
                    </label>

                    <label className="et-modal-field">
                        <span className="et-studio-field__l">Effects:</span>
                        <textarea
                            className="et-studio-textarea"
                            rows={2}
                            value={effects}
                            onChange={(e) => setEffects(e.target.value)}
                        />
                    </label>

                    <div className="et-modal-field">
                        <div className="et-studio-desc-head">
                            <span className="et-studio-field__l">Description:</span>
                            <label className="et-studio-check-inline">
                                <input
                                    type="checkbox"
                                    checked={aiMode}
                                    onChange={(e) => {
                                        setAiMode(e.target.checked);
                                        setArchitectErr('');
                                    }}
                                />
                                <span>Generate with AI</span>
                            </label>
                        </div>
                        {aiMode ? (
                            <>
                                <textarea
                                    className="et-studio-textarea"
                                    rows={4}
                                    value={seed}
                                    placeholder="Paste item lore or notes — Generate fills the description"
                                    onChange={(e) => setSeed(e.target.value)}
                                    autoFocus
                                />
                                <div className="et-mech-flat__row" style={{ marginTop: '0.45rem' }}>
                                    <GhostButton
                                        type="button"
                                        className="et-studio-btn et-studio-btn--sm"
                                        disabled={architectBusy || !seed.trim()}
                                        onClick={runArchitect}
                                        aria-busy={architectBusy || undefined}
                                    >
                                        {architectBusy ? (
                                            <>
                                                <EtInlineSpinner />
                                                Generating…
                                            </>
                                        ) : (
                                            'Generate'
                                        )}
                                    </GhostButton>
                                </div>
                                {architectBanner ? <StudioBanner variant="ok">{architectBanner}</StudioBanner> : null}
                                {architectErr ? <StudioBanner variant="err">{architectErr}</StudioBanner> : null}
                            </>
                        ) : (
                            <textarea
                                className="et-studio-textarea"
                                rows={4}
                                value={description}
                                placeholder="What the item is and does in play"
                                onChange={(e) => setDescription(e.target.value)}
                            />
                        )}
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
