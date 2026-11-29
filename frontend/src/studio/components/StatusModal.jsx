import { useCallback, useEffect, useRef, useState } from 'react';
import CustomSelect from '../../components/ui/CustomSelect';
import GhostButton from '../../components/ui/GhostButton';
import PrimaryButton from '../../components/ui/PrimaryButton';
import EtInlineSpinner from '../../components/ui/EtInlineSpinner';
import useBackdropClose from '../../hooks/useBackdropClose';
import CraftEntityHeader from './CraftEntityHeader';
import StudioBanner from './StudioBanner';
import StudioTagsField from './StudioTagsField';

function toDisplayUrl(apiBase, raw) {
    if (!raw) return '';
    if (raw.startsWith('blob:') || raw.startsWith('http') || raw.startsWith('data:')) return raw;
    const path = raw.startsWith('/') ? raw : `/${raw}`;
    return `${apiBase.replace(/\/$/, '')}${path}`;
}

function emptyMechanics() {
    return {
        block_techniques: false,
        tickEnabled: false,
        tickMode: 'lose',
        tickAmount: 5,
        tickStat: 'hp',
        tickBar: '',
        adjustEnabled: false,
        adjustStat: 'hp',
        adjustBar: '',
        adjustDelta: -2,
        autoExpire: true,
        durationDefault: 3,
    };
}

function mechanicsFromEntry(existing) {
    const m = existing?.mechanics && typeof existing.mechanics === 'object'
        ? existing.mechanics
        : {};
    const tick = m.tick && typeof m.tick === 'object' ? m.tick : null;
    const adjust = m.adjust && typeof m.adjust === 'object' ? m.adjust : null;
    const autoExpire = m.auto_expire !== false;
    return {
        block_techniques: Boolean(m.block_techniques),
        tickEnabled: Boolean(tick),
        tickMode: tick?.mode === 'gain' ? 'gain' : 'lose',
        tickAmount: Math.abs(Number(tick?.amount) || 5),
        tickStat: tick?.stat === 'energy' ? 'energy' : 'hp',
        tickBar: tick?.stat && tick.stat !== 'hp' && tick.stat !== 'energy' ? String(tick.stat) : '',
        adjustEnabled: Boolean(adjust),
        adjustStat: adjust?.stat === 'energy' ? 'energy' : 'hp',
        adjustBar: adjust?.stat && adjust.stat !== 'hp' && adjust.stat !== 'energy' ? String(adjust.stat) : '',
        adjustDelta: Number(adjust?.delta) || -2,
        autoExpire,
        durationDefault: autoExpire
            ? Math.max(1, Number(m.duration_default) || 3)
            : 3,
    };
}

function statusStat(select, bar) {
    const custom = String(bar || '').trim();
    if (custom) return custom;
    return select === 'energy' ? 'energy' : 'hp';
}

function mechanicsToPayload(ui) {
    const out = {
        block_techniques: Boolean(ui.block_techniques),
        auto_expire: Boolean(ui.autoExpire),
        duration_default: ui.autoExpire ? Math.max(1, Number(ui.durationDefault) || 3) : null,
        tick: null,
        adjust: null,
    };
    if (ui.tickEnabled) {
        out.tick = {
            mode: ui.tickMode === 'gain' ? 'gain' : 'lose',
            amount: Math.max(1, Math.abs(Number(ui.tickAmount) || 1)),
            stat: statusStat(ui.tickStat, ui.tickBar),
        };
    }
    if (ui.adjustEnabled) {
        const delta = Number(ui.adjustDelta) || 0;
        if (delta !== 0) {
            out.adjust = {
                stat: statusStat(ui.adjustStat, ui.adjustBar),
                delta,
            };
        }
    }
    return out;
}

export default function StatusModal({
    apiBase,
    existing = null,
    onClose,
    onCreated,
}) {
    const base = apiBase.replace(/\/$/, '');
    const isEdit = Boolean(existing?.id);
    const [name, setName] = useState(existing?.name || '');
    const [description, setDescription] = useState(existing?.description || '');
    const [tagsText, setTagsText] = useState(
        Array.isArray(existing?.tags) ? existing.tags.join(', ') : '',
    );
    const [mech, setMech] = useState(() => (
        existing ? mechanicsFromEntry(existing) : emptyMechanics()
    ));
    const [busy, setBusy] = useState(false);
    const [iconBusy, setIconBusy] = useState(false);
    const [iconError, setIconError] = useState('');
    const [iconName, setIconName] = useState(existing?.icon_name || '');
    const [previewSrc, setPreviewSrc] = useState(() => toDisplayUrl(base, existing?.image || ''));
    const [error, setError] = useState('');
    const [tagSuggestions, setTagSuggestions] = useState([]);
    const [seed, setSeed] = useState('');
    const [aiMode, setAiMode] = useState(false);
    const [architectBusy, setArchitectBusy] = useState(false);
    const [architectErr, setArchitectErr] = useState('');
    const [architectBanner, setArchitectBanner] = useState('');
    const pendingIconRef = useRef(null);
    const createdIdRef = useRef(existing?.id || '');
    const { ref: overlayRef, onMouseDown: onOverlayMouseDown, onClick: onOverlayClick } =
        useBackdropClose(onClose);

    useEffect(() => {
        setPreviewSrc(toDisplayUrl(base, existing?.image || ''));
        setIconName(existing?.icon_name || '');
        createdIdRef.current = existing?.id || '';
        if (existing) setMech(mechanicsFromEntry(existing));
    }, [base, existing?.id, existing?.image, existing?.icon_name, existing?.mechanics]);

    useEffect(() => () => {
        if (previewSrc.startsWith('blob:')) URL.revokeObjectURL(previewSrc);
    }, [previewSrc]);

    useEffect(() => {
        let cancelled = false;
        (async () => {
            try {
                const r = await fetch(`${base}/api/library/status`);
                if (!r.ok || cancelled) return;
                const rows = await r.json();
                const tags = [];
                for (const s of Array.isArray(rows) ? rows : []) {
                    for (const tag of s?.tags || []) {
                        if (tag) tags.push(String(tag));
                    }
                }
                if (!cancelled) {
                    setTagSuggestions([...new Set(tags.map((t) => t.trim()).filter(Boolean))]);
                }
            } catch { /* */ }
        })();
        return () => { cancelled = true; };
    }, [base]);

    const patchMech = (partial) => setMech((prev) => ({ ...prev, ...partial }));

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
            const res = await fetch(`${base}/api/studio/analyst/status`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ description: prose }),
            });
            if (!res.ok) {
                setArchitectErr((await res.text()) || 'Generation failed');
                return;
            }
            const data = await res.json();
            if (data.name?.trim()) setName(String(data.name).trim());
            if (data.description?.trim()) setDescription(String(data.description).trim());
            if (Array.isArray(data.tags) && data.tags.length) {
                setTagsText(data.tags.map((t) => String(t).trim()).filter(Boolean).join(', '));
            }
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

    const uploadIcon = useCallback(async (statusId, file) => {
        if (!statusId || !file) return;
        setIconBusy(true);
        setIconError('');
        try {
            const fd = new FormData();
            fd.append('file', file);
            const r = await fetch(`${base}/api/library/status/${encodeURIComponent(statusId)}/icon`, {
                method: 'POST',
                body: fd,
            });
            if (!r.ok) {
                const txt = await r.text();
                throw new Error(txt || `Upload failed (${r.status})`);
            }
            const data = await r.json();
            setPreviewSrc(toDisplayUrl(base, data.image || ''));
            setIconName('');
            await fetch(`${base}/api/library/status/${encodeURIComponent(statusId)}`, {
                method: 'PATCH',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ icon_name: '' }),
            });
        } catch (e) {
            setIconError(e?.message || 'Icon upload failed');
        } finally {
            setIconBusy(false);
        }
    }, [base]);

    const handleIconFile = (file) => {
        if (!file) return;
        if (previewSrc.startsWith('blob:')) URL.revokeObjectURL(previewSrc);
        setPreviewSrc(URL.createObjectURL(file));
        setIconName('');
        const sid = createdIdRef.current || existing?.id;
        if (sid) {
            void uploadIcon(sid, file);
        } else {
            pendingIconRef.current = file;
        }
    };

    const handlePickLibraryIcon = async (id) => {
        setIconError('');
        pendingIconRef.current = null;
        if (previewSrc.startsWith('blob:')) URL.revokeObjectURL(previewSrc);
        setPreviewSrc('');
        setIconName(id);
        const sid = createdIdRef.current || existing?.id;
        if (!sid) return;
        setIconBusy(true);
        try {
            await fetch(`${base}/api/library/status/${encodeURIComponent(sid)}`, {
                method: 'PATCH',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ icon_name: id }),
            });
        } catch (e) {
            setIconError(e?.message || 'Could not save icon');
        } finally {
            setIconBusy(false);
        }
    };

    const handleClearArt = async () => {
        pendingIconRef.current = null;
        if (previewSrc.startsWith('blob:')) URL.revokeObjectURL(previewSrc);
        setPreviewSrc('');
        setIconName('');
        const sid = createdIdRef.current || existing?.id;
        if (!sid) return;
        try {
            await fetch(`${base}/api/library/status/${encodeURIComponent(sid)}`, {
                method: 'PATCH',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ icon_name: '' }),
            });
        } catch { /* */ }
    };

    const submit = async () => {
        const trimmed = name.trim();
        if (!trimmed || busy) return;
        setBusy(true);
        setError('');
        try {
            const tags = tagsText
                .split(',')
                .map((t) => t.trim())
                .filter(Boolean);
            const body = {
                name: trimmed,
                description: description.trim(),
                tags,
                icon_name: iconName,
                mechanics: mechanicsToPayload(mech),
            };
            let r;
            if (isEdit) {
                r = await fetch(`${base}/api/library/status/${encodeURIComponent(existing.id)}`, {
                    method: 'PATCH',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify(body),
                });
            } else {
                r = await fetch(`${base}/api/library/status`, {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify(body),
                });
            }
            if (!r.ok) {
                const txt = await r.text();
                throw new Error(txt || `Save failed (${r.status})`);
            }
            const saved = await r.json();
            createdIdRef.current = saved.id;
            if (pendingIconRef.current) {
                await uploadIcon(saved.id, pendingIconRef.current);
                pendingIconRef.current = null;
            }
            onCreated?.(saved);
            onClose?.();
        } catch (e) {
            setError(e?.message || 'Save failed');
        } finally {
            setBusy(false);
        }
    };

    const factBits = [];
    if (mech.block_techniques) factBits.push('Blocks techniques');
    if (mech.tickEnabled) {
        factBits.push(
            `${mech.tickMode === 'gain' ? '+' : '−'}${mech.tickAmount} ${statusStat(mech.tickStat, mech.tickBar)}/turn`,
        );
    }
    if (mech.adjustEnabled) {
        const sign = mech.adjustDelta > 0 ? '+' : '';
        factBits.push(`${sign}${mech.adjustDelta} ${statusStat(mech.adjustStat, mech.adjustBar)}`);
    }
    if (mech.autoExpire) factBits.push(`${mech.durationDefault} turns`);
    else factBits.push('Until cleared');

    return (
        <div
            ref={overlayRef}
            className="et-modal-overlay"
            role="presentation"
            onMouseDown={onOverlayMouseDown}
            onClick={onOverlayClick}
        >
            <div
                className="et-modal et-modal--wide"
                role="dialog"
                aria-modal="true"
                aria-label={isEdit ? 'Edit status effect' : 'New status effect'}
            >
                <div className="et-modal-content">
                    <h3 className="et-modal-title">{isEdit ? 'Edit status effect' : 'New status effect'}</h3>
                    {error ? <div className="et-studio-banner et-studio-banner--err">{error}</div> : null}
                    <CraftEntityHeader
                        kind="status"
                        title={name}
                        description={description}
                        facts={[
                            { label: 'Tags', value: tagsText },
                            { label: 'Effect', value: factBits.join(', ') },
                        ]}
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
                            className="et-studio-input"
                            value={name}
                            onChange={(e) => setName(e.target.value)}
                            placeholder="Ash Lung"
                            autoFocus
                        />
                    </label>
                    <label className="et-modal-field">
                        <span className="et-studio-field__l">Tags</span>
                        <StudioTagsField
                            value={tagsText}
                            onChange={setTagsText}
                            suggestions={tagSuggestions}
                            placeholder="injury, ash…"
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
                                    rows={3}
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
                                rows={3}
                                value={description}
                                onChange={(e) => setDescription(e.target.value)}
                            />
                        )}
                    </div>

                    <div className="et-mech-flat">
                        <div className="et-mech-flat__row">
                            <span className="et-mech-flat__label">Effect</span>
                            <label className="et-studio-check-inline">
                                <input
                                    type="checkbox"
                                    checked={mech.block_techniques}
                                    onChange={(e) => patchMech({ block_techniques: e.target.checked })}
                                />
                                <span>Block techniques</span>
                            </label>
                        </div>

                        <div className="et-mech-flat__row">
                            <span className="et-mech-flat__label">Tick</span>
                            <label className="et-studio-check-inline">
                                <input
                                    type="checkbox"
                                    checked={mech.tickEnabled}
                                    onChange={(e) => patchMech({ tickEnabled: e.target.checked })}
                                />
                                <span>Each turn</span>
                            </label>
                            {mech.tickEnabled ? (
                                <>
                                    <CustomSelect
                                        className="et-status-mech__select"
                                        value={mech.tickMode}
                                        onChange={(next) => patchMech({ tickMode: next })}
                                        options={[
                                            { value: 'lose', label: 'Lose' },
                                            { value: 'gain', label: 'Gain' },
                                        ]}
                                        aria-label="Tick mode"
                                    />
                                    <input
                                        type="number"
                                        min={1}
                                        className="et-studio-input et-mech-flat__num"
                                        value={mech.tickAmount}
                                        onChange={(e) => patchMech({ tickAmount: e.target.value })}
                                        aria-label="Tick amount"
                                    />
                                    <span className="et-mech-flat__unit">of</span>
                                    <CustomSelect
                                        className="et-status-mech__select"
                                        value={mech.tickStat}
                                        onChange={(next) => patchMech({ tickStat: next })}
                                        options={[
                                            { value: 'hp', label: 'HP' },
                                            { value: 'energy', label: 'Energy' },
                                        ]}
                                        aria-label="Tick resource"
                                    />
                                    <input
                                        className="et-studio-input et-mech-flat__num"
                                        value={mech.tickBar}
                                        placeholder="Bar"
                                        aria-label="Tick bar"
                                        onChange={(e) => patchMech({ tickBar: e.target.value })}
                                    />
                                </>
                            ) : null}
                        </div>

                        <div className="et-mech-flat__row">
                            <span className="et-mech-flat__label">Adjust</span>
                            <label className="et-studio-check-inline">
                                <input
                                    type="checkbox"
                                    checked={mech.adjustEnabled}
                                    onChange={(e) => patchMech({ adjustEnabled: e.target.checked })}
                                />
                                <span>On apply</span>
                            </label>
                            {mech.adjustEnabled ? (
                                <>
                                    <CustomSelect
                                        className="et-status-mech__select"
                                        value={mech.adjustStat}
                                        onChange={(next) => patchMech({ adjustStat: next })}
                                        options={[
                                            { value: 'hp', label: 'HP' },
                                            { value: 'energy', label: 'Energy' },
                                        ]}
                                        aria-label="Adjust resource"
                                    />
                                    <input
                                        className="et-studio-input et-mech-flat__num"
                                        value={mech.adjustBar}
                                        placeholder="Bar"
                                        aria-label="Adjust bar"
                                        onChange={(e) => patchMech({ adjustBar: e.target.value })}
                                    />
                                    <span className="et-mech-flat__unit">by</span>
                                    <input
                                        type="number"
                                        className="et-studio-input et-mech-flat__num"
                                        value={mech.adjustDelta}
                                        onChange={(e) => patchMech({ adjustDelta: e.target.value })}
                                        aria-label="Adjust amount"
                                    />
                                </>
                            ) : null}
                        </div>

                        <div className="et-mech-flat__row">
                            <span className="et-mech-flat__label">Duration</span>
                            <label className="et-studio-check-inline">
                                <input
                                    type="radio"
                                    name="status-duration"
                                    checked={mech.autoExpire}
                                    onChange={() => patchMech({ autoExpire: true })}
                                />
                                <span>Lasts</span>
                            </label>
                            <input
                                type="number"
                                min={1}
                                className="et-studio-input et-mech-flat__num"
                                value={mech.durationDefault}
                                disabled={!mech.autoExpire}
                                onChange={(e) => patchMech({ durationDefault: e.target.value })}
                                aria-label="Duration in turns"
                            />
                            <span className="et-mech-flat__unit">turns</span>
                            <label className="et-studio-check-inline">
                                <input
                                    type="radio"
                                    name="status-duration"
                                    checked={!mech.autoExpire}
                                    onChange={() => patchMech({ autoExpire: false })}
                                />
                                <span>Until cleared</span>
                            </label>
                        </div>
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
                        {busy ? 'Saving…' : isEdit ? 'Save' : 'Create'}
                    </PrimaryButton>
                </div>
            </div>
        </div>
    );
}
