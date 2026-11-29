import { useState } from 'react';
import CustomSelect from '../../components/ui/CustomSelect';
import GhostButton from '../../components/ui/GhostButton';
import PrimaryButton from '../../components/ui/PrimaryButton';
import useBackdropClose from '../../hooks/useBackdropClose';
import StudioTagsField from './StudioTagsField';
import { Icons } from '../../components/ui/Icons';

function emptyBand() {
    return {
        min: 0,
        max: 30,
        caption: '',
        instruction: '',
        block_techniques: false,
        tickEnabled: false,
        tickMode: 'lose',
        tickAmount: 1,
    };
}

function bandsFromEntry(existing) {
    const rows = Array.isArray(existing?.bands) ? existing.bands : [];
    if (!rows.length) return [emptyBand()];
    return rows.map((row) => ({
        min: Number(row?.min) || 0,
        max: Number(row?.max) || 0,
        caption: String(row?.caption || ''),
        instruction: String(row?.instruction || ''),
        block_techniques: Boolean(row?.block_techniques),
        tickEnabled: Boolean(row?.tick),
        tickMode: row?.tick?.mode === 'gain' ? 'gain' : 'lose',
        tickAmount: Math.abs(Number(row?.tick?.amount) || 1),
    }));
}

function bandsToPayload(rows) {
    return (rows || []).map((row) => {
        const band = {
            min: Number(row.min) || 0,
            max: Number(row.max) || 0,
            caption: String(row.caption || '').trim(),
            instruction: String(row.instruction || '').trim(),
            block_techniques: Boolean(row.block_techniques),
            tick: null,
        };
        if (row.tickEnabled) {
            band.tick = {
                mode: row.tickMode === 'gain' ? 'gain' : 'lose',
                amount: Math.max(1, Math.abs(Number(row.tickAmount) || 1)),
            };
        }
        return band;
    });
}

export default function BarModal({ apiBase, existing = null, onClose, onCreated }) {
    const base = apiBase.replace(/\/$/, '');
    const isEdit = Boolean(existing?.id);
    const [name, setName] = useState(existing?.name || '');
    const [description, setDescription] = useState(existing?.description || '');
    const [tagsText, setTagsText] = useState(
        Array.isArray(existing?.tags) ? existing.tags.join(', ') : '',
    );
    const [color, setColor] = useState(existing?.color || '#c4a35a');
    const [minimum, setMinimum] = useState(existing?.minimum ?? 0);
    const [maximum, setMaximum] = useState(existing?.maximum ?? 100);
    const [start, setStart] = useState(existing?.start ?? 0);
    const [bands, setBands] = useState(() => bandsFromEntry(existing));
    const [busy, setBusy] = useState(false);
    const [error, setError] = useState('');
    const { ref: overlayRef, onMouseDown: onOverlayMouseDown, onClick: onOverlayClick } =
        useBackdropClose(onClose);

    const patchBand = (index, partial) => {
        setBands((rows) => rows.map((row, i) => (i === index ? { ...row, ...partial } : row)));
    };

    const submit = async () => {
        const trimmed = name.trim();
        if (!trimmed || busy) return;
        setBusy(true);
        setError('');
        try {
            const body = {
                name: trimmed,
                description: description.trim(),
                tags: tagsText.split(',').map((t) => t.trim()).filter(Boolean),
                color,
                minimum: Number(minimum) || 0,
                maximum: Number(maximum) || 0,
                start: Number(start) || 0,
                bands: bandsToPayload(bands),
            };
            const url = isEdit
                ? `${base}/api/library/bars/${encodeURIComponent(existing.id)}`
                : `${base}/api/library/bars`;
            const r = await fetch(url, {
                method: isEdit ? 'PATCH' : 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify(body),
            });
            if (!r.ok) {
                throw new Error((await r.text()) || `Save failed (${r.status})`);
            }
            const saved = await r.json();
            onCreated?.(saved);
            onClose?.();
        } catch (err) {
            setError(err?.message || 'Save failed');
        } finally {
            setBusy(false);
        }
    };

    return (
        <div
            ref={overlayRef}
            className="et-modal-overlay"
            role="presentation"
            onMouseDown={onOverlayMouseDown}
            onClick={onOverlayClick}
        >
            <div className="et-modal et-modal--wide" role="dialog" aria-modal="true" aria-label={isEdit ? 'Edit bar' : 'New bar'}>
                <div className="et-modal-content">
                    <h3 className="et-modal-title">{isEdit ? 'Edit bar' : 'New bar'}</h3>
                    {error ? <div className="et-studio-banner et-studio-banner--err">{error}</div> : null}
                    <label className="et-modal-field">
                        <span className="et-studio-field__l">Name</span>
                        <input className="et-studio-input" value={name} onChange={(e) => setName(e.target.value)} autoFocus />
                    </label>
                    <label className="et-modal-field">
                        <span className="et-studio-field__l">Tags</span>
                        <StudioTagsField value={tagsText} onChange={setTagsText} placeholder="pool, risk…" />
                    </label>
                    <label className="et-modal-field">
                        <span className="et-studio-field__l">Description</span>
                        <textarea className="et-studio-textarea" rows={2} value={description} onChange={(e) => setDescription(e.target.value)} />
                    </label>
                    <div className="et-mech-flat">
                        <div className="et-mech-flat__row">
                            <span className="et-mech-flat__label">Min</span>
                            <input
                                className="et-studio-input et-mech-flat__num"
                                type="number"
                                value={minimum}
                                aria-label="Minimum"
                                onChange={(e) => setMinimum(e.target.value)}
                            />
                            <span className="et-mech-flat__label">Max</span>
                            <input
                                className="et-studio-input et-mech-flat__num"
                                type="number"
                                value={maximum}
                                aria-label="Maximum"
                                onChange={(e) => setMaximum(e.target.value)}
                            />
                            <span className="et-mech-flat__label">Start</span>
                            <input
                                className="et-studio-input et-mech-flat__num"
                                type="number"
                                value={start}
                                aria-label="Start"
                                onChange={(e) => setStart(e.target.value)}
                            />
                            <span className="et-mech-flat__label">Color</span>
                            <input
                                className="et-studio-input et-mech-flat__color"
                                type="color"
                                value={color}
                                aria-label="Color"
                                onChange={(e) => setColor(e.target.value)}
                            />
                        </div>
                    </div>
                    {bands.map((band, index) => (
                        <div key={index} className="et-mech-flat">
                            <div className="et-mech-flat__row">
                                <span className="et-mech-flat__label">Band</span>
                                <span className="et-mech-flat__unit">{index + 1}</span>
                                <GhostButton
                                    type="button"
                                    className="et-icon-action et-icon-action--remove"
                                    title="Remove band"
                                    aria-label={`Remove band ${index + 1}`}
                                    onClick={() => setBands((rows) => rows.filter((_, i) => i !== index))}
                                >
                                    <Icons.Trash aria-hidden />
                                </GhostButton>
                            </div>
                            <div className="et-mech-flat__row">
                                <span className="et-mech-flat__label">From</span>
                                <input
                                    className="et-studio-input et-mech-flat__num"
                                    type="number"
                                    value={band.min}
                                    aria-label={`Band ${index + 1} from`}
                                    onChange={(e) => patchBand(index, { min: e.target.value })}
                                />
                                <span className="et-mech-flat__label">To</span>
                                <input
                                    className="et-studio-input et-mech-flat__num"
                                    type="number"
                                    value={band.max}
                                    aria-label={`Band ${index + 1} to`}
                                    onChange={(e) => patchBand(index, { max: e.target.value })}
                                />
                            </div>
                            <div className="et-mech-flat__row">
                                <span className="et-mech-flat__label">Caption</span>
                                <input
                                    className="et-studio-input et-mech-flat__grow"
                                    value={band.caption}
                                    aria-label={`Band ${index + 1} caption`}
                                    onChange={(e) => patchBand(index, { caption: e.target.value })}
                                />
                            </div>
                            <div className="et-mech-flat__row">
                                <span className="et-mech-flat__label">Instruction</span>
                                <input
                                    className="et-studio-input et-mech-flat__grow"
                                    value={band.instruction}
                                    aria-label={`Band ${index + 1} instruction`}
                                    onChange={(e) => patchBand(index, { instruction: e.target.value })}
                                />
                            </div>
                            <div className="et-mech-flat__row">
                                <span className="et-mech-flat__label">Effect</span>
                                <label className="et-studio-check-inline">
                                    <input
                                        type="checkbox"
                                        checked={band.block_techniques}
                                        onChange={(e) => patchBand(index, { block_techniques: e.target.checked })}
                                    />
                                    <span>Block techniques</span>
                                </label>
                            </div>
                            <div className="et-mech-flat__row">
                                <span className="et-mech-flat__label">Tick</span>
                                <label className="et-studio-check-inline">
                                    <input
                                        type="checkbox"
                                        checked={band.tickEnabled}
                                        onChange={(e) => patchBand(index, { tickEnabled: e.target.checked })}
                                    />
                                    <span>Each turn</span>
                                </label>
                                {band.tickEnabled ? (
                                    <>
                                        <CustomSelect
                                            className="et-status-mech__select"
                                            value={band.tickMode}
                                            onChange={(next) => patchBand(index, { tickMode: next })}
                                            options={[
                                                { value: 'lose', label: 'Lose' },
                                                { value: 'gain', label: 'Gain' },
                                            ]}
                                            aria-label="Tick mode"
                                        />
                                        <input
                                            className="et-studio-input et-mech-flat__num"
                                            type="number"
                                            min={1}
                                            value={band.tickAmount}
                                            aria-label="Tick amount"
                                            onChange={(e) => patchBand(index, { tickAmount: e.target.value })}
                                        />
                                    </>
                                ) : null}
                            </div>
                        </div>
                    ))}
                    {bands.length < 8 ? (
                        <GhostButton type="button" className="et-studio-btn et-studio-btn--sm" onClick={() => setBands((rows) => [...rows, emptyBand()])}>
                            Add band
                        </GhostButton>
                    ) : null}
                </div>
                <div className="et-modal-footer">
                    <GhostButton type="button" className="et-studio-btn" onClick={onClose}>Cancel</GhostButton>
                    <PrimaryButton
                        type="button"
                        className="et-studio-btn et-studio-btn--primary"
                        disabled={!name.trim() || busy}
                        onClick={() => { void submit(); }}
                    >
                        {busy ? 'Saving…' : isEdit ? 'Save' : 'Create'}
                    </PrimaryButton>
                </div>
            </div>
        </div>
    );
}
