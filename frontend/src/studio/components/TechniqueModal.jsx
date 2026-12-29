import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import GhostButton from '../../components/ui/GhostButton';
import PrimaryButton from '../../components/ui/PrimaryButton';
import EtInlineSpinner from '../../components/ui/EtInlineSpinner';
import useBackdropClose from '../../hooks/useBackdropClose';
import CraftEntityHeader from './CraftEntityHeader';
import EditingContextSelect from './EditingContextSelect';
import StudioBanner from './StudioBanner';
import StudioTagsField from './StudioTagsField';
import StudioSuggestInput from './StudioSuggestInput';

function toDisplayUrl(apiBase, raw) {
    if (!raw) return '';
    if (raw.startsWith('blob:') || raw.startsWith('http') || raw.startsWith('data:')) return raw;
    const path = raw.startsWith('/') ? raw : `/${raw}`;
    return `${apiBase.replace(/\/$/, '')}${path}`;
}

const DAMAGE_LEVELS = [
    ['', 'Not set: only /use hurts'],
    ['none', 'None'],
    ['minor', 'Minor'],
    ['medium', 'Medium'],
    ['major', 'Major'],
    ['fatal', 'Fatal'],
];

function emptyMechUi() {
    return {
        energyCost: 10,
        cooldown: 0,
        damage: '',
        appliesStatus: '',
        requiresTechnique: '',
    };
}

function mechUiFromEntry(existing) {
    const m = existing?.mechanics && typeof existing.mechanics === 'object'
        ? existing.mechanics
        : null;
    if (!m) return emptyMechUi();
    return {
        energyCost: Math.max(0, Number(m.energy_cost) || 0),
        cooldown: Math.max(0, Number(m.cooldown) || 0),
        damage: String(m.impact_severity || m.damage_tier || ''),
        appliesStatus: String(m.applies_status || ''),
        requiresTechnique: String(m.requires_technique || ''),
    };
}

function mechToPayload(ui) {
    return {
        energy_cost: Math.max(0, Number(ui.energyCost) || 0),
        cooldown: Math.max(0, Number(ui.cooldown) || 0),
        applies_status: String(ui.appliesStatus || '').trim(),
        requires_technique: String(ui.requiresTechnique || '').trim(),
        // Last and only when set, like the engine writes it: an untouched technique must compare equal.
        ...(ui.damage ? { impact_severity: ui.damage } : {}),
    };
}

function libraryTechniqueFields(existing) {
    return {
        name: existing?.name || '',
        description: existing?.description || '',
        cost: existing?.cost || '',
        requirements: existing?.requirements || '',
        tags: Array.isArray(existing?.tags) ? [...existing.tags] : [],
        icon_name: existing?.icon_name || '',
        mechanics: existing?.mechanics && typeof existing.mechanics === 'object'
            ? { ...existing.mechanics }
            : null,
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
    if (String(form.icon_name || '') !== String(library.icon_name || '')) {
        patch.icon_name = form.icon_name || '';
    }
    const libMech = JSON.stringify(library.mechanics || null);
    const formMech = JSON.stringify(form.mechanics || null);
    if (libMech !== formMech) {
        patch.mechanics = form.mechanics;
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
    const [aiMode, setAiMode] = useState(false);
    const [architectBusy, setArchitectBusy] = useState(false);
    const [architectErr, setArchitectErr] = useState('');
    const [architectBanner, setArchitectBanner] = useState('');
    const [previewSrc, setPreviewSrc] = useState('');
    const [iconName, setIconName] = useState(existing?.icon_name || '');
    const [iconBusy, setIconBusy] = useState(false);
    const [iconError, setIconError] = useState('');
    const [mech, setMech] = useState(() => mechUiFromEntry(existing));
    const [tagSuggestions, setTagSuggestions] = useState([]);
    const [techniqueSuggest, setTechniqueSuggest] = useState([]);
    const [statusSuggest, setStatusSuggest] = useState([]);
    const { ref: overlayRef, onMouseDown: onOverlayMouseDown, onClick: onOverlayClick } =
        useBackdropClose(onClose);
    const pendingIconRef = useRef(null);
    const blobUrlRef = useRef(null);

    const patchMech = (partial) => setMech((prev) => ({ ...prev, ...partial }));

    const applyFormFields = useCallback((fields) => {
        setName(fields.name || '');
        setDescription(fields.description || '');
        setCost(fields.cost || '');
        setRequirements(fields.requirements || '');
        setTags((fields.tags || []).join(', '));
        setIconName(fields.icon_name || '');
        setMech(mechUiFromEntry({ mechanics: fields.mechanics }));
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
                icon_name: lib.icon_name || '',
                mechanics: patch.mechanics ?? lib.mechanics,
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

    useEffect(() => {
        if (blobUrlRef.current) {
            URL.revokeObjectURL(blobUrlRef.current);
            blobUrlRef.current = null;
        }
        if (existing?.image) {
            const busted = existing.image.includes('?')
                ? existing.image
                : `${existing.image}?t=${Date.now()}`;
            setPreviewSrc(toDisplayUrl(base, busted));
        } else {
            setPreviewSrc('');
        }
        setIconName(existing?.icon_name || '');
        pendingIconRef.current = null;
        setIconError('');
    }, [base, existing?.id, existing?.image, existing?.icon_name]);

    useEffect(() => {
        let cancelled = false;
        (async () => {
            try {
                const [techRes, statusRes] = await Promise.all([
                    fetch(`${base}/api/library/techniques`),
                    fetch(`${base}/api/library/status`),
                ]);
                if (cancelled) return;
                const techs = techRes.ok ? await techRes.json() : [];
                const statuses = statusRes.ok ? await statusRes.json() : [];
                const tagSet = [];
                const techNames = [];
                for (const t of Array.isArray(techs) ? techs : []) {
                    if (t?.name) techNames.push(String(t.name));
                    else if (t?.id) techNames.push(String(t.id));
                    for (const tag of t?.tags || []) {
                        if (tag) tagSet.push(String(tag));
                    }
                }
                const statusNames = [];
                for (const s of Array.isArray(statuses) ? statuses : []) {
                    if (s?.name) statusNames.push(String(s.name));
                    for (const tag of s?.tags || []) {
                        if (tag) tagSet.push(String(tag));
                    }
                }
                setTagSuggestions([...new Set(tagSet.map((t) => t.trim()).filter(Boolean))]);
                setTechniqueSuggest([...new Set(techNames.map((t) => t.trim()).filter(Boolean))]);
                setStatusSuggest([...new Set(statusNames.map((t) => t.trim()).filter(Boolean))]);
            } catch { /* */ }
        })();
        return () => { cancelled = true; };
    }, [base]);

    const handleContextChange = (ctx) => {
        setEditingContext(ctx);
    };

    const uploadIcon = async (techniqueId, file) => {
        const fd = new FormData();
        fd.append('file', file);
        const r = await fetch(`${base}/api/library/techniques/${encodeURIComponent(techniqueId)}/icon`, {
            method: 'POST',
            body: fd,
        });
        if (!r.ok) throw new Error(await r.text() || 'Icon upload failed');
        return r.json();
    };

    const handleIconFile = async (file) => {
        if (!file) return;
        setIconError('');
        setIconBusy(true);
        try {
            if (blobUrlRef.current) URL.revokeObjectURL(blobUrlRef.current);
            const url = URL.createObjectURL(file);
            blobUrlRef.current = url;
            setPreviewSrc(url);
            setIconName('');
            if (existing?.id && !isWorldContext) {
                await uploadIcon(existing.id, file);
                pendingIconRef.current = null;
            } else {
                pendingIconRef.current = file;
            }
        } catch (err) {
            setIconError(String(err.message || err));
        }
        setIconBusy(false);
    };

    const handlePickLibraryIcon = (id) => {
        pendingIconRef.current = null;
        if (blobUrlRef.current) {
            URL.revokeObjectURL(blobUrlRef.current);
            blobUrlRef.current = null;
        }
        setPreviewSrc('');
        setIconName(id || '');
        setIconError('');
    };

    const handleClearArt = async () => {
        pendingIconRef.current = null;
        if (blobUrlRef.current) {
            URL.revokeObjectURL(blobUrlRef.current);
            blobUrlRef.current = null;
        }
        setIconName('');
        setPreviewSrc('');
        if (!existing?.id) return;
        try {
            await fetch(`${base}/api/library/techniques/${encodeURIComponent(existing.id)}`, {
                method: 'PATCH',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ icon_name: '' }),
            });
        } catch { /* */ }
    };

    const mergeArchitect = (data) => {
        if (!data || typeof data !== 'object') return;
        if (!isWorldContext && data.name?.trim()) setName(String(data.name).trim());
        if (data.description?.trim()) setDescription(String(data.description).trim());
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
            const res = await fetch(`${base}/api/studio/analyst/technique`, {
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
            const filled = ['name', 'description', 'tags'].filter(
                (k) => data?.[k] && (Array.isArray(data[k]) ? data[k].length : String(data[k]).trim()),
            );
            setArchitectBanner(
                filled.length
                    ? `Filled ${filled.join(', ')}.`
                    : 'Nothing generated. Try longer notes.',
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
        const mechanics = mechToPayload(mech);
        // Keep legacy lore fields stable (no UI); requirements mirror the real gate for RAG.
        const reqLabel = mechanics.requires_technique || requirements || '';
        try {
            if (isWorldContext) {
                const patch = diffTechniquePatch(libraryBase.current, {
                    description,
                    cost,
                    requirements: reqLabel,
                    tags: tagList,
                    icon_name: iconName,
                    mechanics,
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

            const body = {
                name,
                description,
                cost,
                requirements: reqLabel,
                tags: tagList,
                icon_name: iconName,
                mechanics,
            };
            let r;
            if (isEdit) {
                r = await fetch(`${base}/api/library/techniques/${encodeURIComponent(existing.id)}`, {
                    method: 'PATCH',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify(body),
                });
            } else {
                r = await fetch(`${base}/api/library/techniques`, {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify(body),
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

            const pendingFile = pendingIconRef.current;
            if (pendingFile && created?.id) {
                try {
                    await uploadIcon(created.id, pendingFile);
                    pendingIconRef.current = null;
                } catch (err) {
                    setIconError(String(err.message || err));
                    setBusy(false);
                    return;
                }
            }

            onCreated?.(created);
            onClose?.();
        } catch (e) {
            setError(String(e));
        }
        setBusy(false);
    };

    const previewFacts = useMemo(() => {
        const rows = [];
        const energy = Number(mech.energyCost);
        const cd = Number(mech.cooldown);
        const costBits = [];
        if (Number.isFinite(energy)) costBits.push(`${energy} energy`);
        if (cd > 0) costBits.push(`${cd} turn cooldown`);
        else if (Number.isFinite(cd) && cd === 0) costBits.push('no cooldown');
        if (costBits.length) rows.push({ label: 'Costs', value: costBits.join(', ') });
        if (mech.damage) {
            rows.push({ label: 'Damage', value: DAMAGE_LEVELS.find(([v]) => v === mech.damage)?.[1] || mech.damage });
        }
        if (mech.requiresTechnique.trim()) {
            rows.push({ label: 'Needs', value: mech.requiresTechnique.trim() });
        }
        if (mech.appliesStatus.trim()) {
            rows.push({ label: 'Applies', value: mech.appliesStatus.trim() });
        }
        if (tags.trim()) rows.push({ label: 'Tags', value: tags });
        return rows;
    }, [mech, tags]);

    return (
        <div
            ref={overlayRef}
            className="et-modal-overlay"
            onMouseDown={onOverlayMouseDown}
            onClick={onOverlayClick}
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
                        </div>
                    ) : null}
                    {error && <div className="et-studio-banner et-studio-banner--err">{error}</div>}

                    <CraftEntityHeader
                        kind="technique"
                        title={name}
                        description={description}
                        facts={previewFacts}
                        imageSrc={previewSrc}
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

                    <div className="et-mech-flat">
                        <div className="et-mech-flat__row">
                            <span className="et-mech-flat__label">Cost</span>
                            <input
                                type="number"
                                min={0}
                                className="et-studio-input et-mech-flat__num"
                                value={mech.energyCost}
                                onChange={(e) => patchMech({ energyCost: e.target.value })}
                                aria-label="Energy cost"
                            />
                            <span className="et-mech-flat__unit">energy</span>
                            <input
                                type="number"
                                min={0}
                                className="et-studio-input et-mech-flat__num"
                                value={mech.cooldown}
                                onChange={(e) => patchMech({ cooldown: e.target.value })}
                                aria-label="Cooldown"
                            />
                            <span className="et-mech-flat__unit">turn cooldown</span>
                        </div>
                        <div className="et-mech-flat__row">
                            <span className="et-mech-flat__label">Damage</span>
                            <select
                                className="et-studio-input"
                                value={mech.damage}
                                onChange={(e) => patchMech({ damage: e.target.value })}
                                aria-label="Damage level"
                                title="Each hit rolls inside this level's range. The world sets the ranges."
                            >
                                {DAMAGE_LEVELS.map(([value, label]) => (
                                    <option key={value} value={value}>{label}</option>
                                ))}
                            </select>
                        </div>
                        <div className="et-mech-flat__row">
                            <span className="et-mech-flat__label">Needs</span>
                            <StudioSuggestInput
                                value={mech.requiresTechnique}
                                onChange={(v) => patchMech({ requiresTechnique: v })}
                                suggestions={techniqueSuggest.filter(
                                    (t) => t.toLowerCase() !== name.trim().toLowerCase(),
                                )}
                                placeholder="Technique id or name"
                                aria-label="Needs technique"
                            />
                        </div>
                        <div className="et-mech-flat__row">
                            <span className="et-mech-flat__label">Applies</span>
                            <StudioSuggestInput
                                value={mech.appliesStatus}
                                onChange={(v) => patchMech({ appliesStatus: v })}
                                suggestions={statusSuggest}
                                placeholder="Status id or name"
                                aria-label="Applies status"
                            />
                        </div>
                    </div>

                    <label className="et-modal-field">
                        <span className="et-studio-field__l">Tags</span>
                        <StudioTagsField
                            value={tags}
                            onChange={setTags}
                            suggestions={tagSuggestions}
                            placeholder="offensive, domain…"
                        />
                    </label>

                    <div className="et-modal-field">
                        <div className="et-studio-desc-head">
                            <span className="et-studio-field__l">Description</span>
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
                                    rows={5}
                                    value={seed}
                                    placeholder="Notes"
                                    onChange={(e) => setSeed(e.target.value)}
                                    autoFocus
                                />
                                <div className="et-mech-flat__row" style={{ marginTop: '0.45rem' }}>
                                    <GhostButton
                                        type="button"
                                        className="et-studio-btn et-studio-btn--sm et-studio-btn--primary et-studio-btn--architect-run"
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
                                rows={5}
                                value={description}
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
                        {busy ? 'Saving…' : isWorldContext ? 'Save world override' : isEdit ? 'Save changes' : 'Create technique'}
                    </PrimaryButton>
                </div>
            </div>
        </div>
    );
}
