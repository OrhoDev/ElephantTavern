import { useCallback, useEffect, useMemo, useState } from 'react';
import GhostButton from '../../components/ui/GhostButton';
import PrimaryButton from '../../components/ui/PrimaryButton';
import CustomSelect from '../../components/ui/CustomSelect';

export default function CharacterImportModal({ apiBase, open, onClose, defaultWorldId, worlds, onImported }) {
    const base = apiBase.replace(/\/$/, '');
    const [tab, setTab] = useState('card');
    const [worldId, setWorldId] = useState('standalone');
    const [file, setFile] = useState(null);
    const [preview, setPreview] = useState(null);
    const [cardErr, setCardErr] = useState('');
    const [paste, setPaste] = useState('');
    const [pasteErr, setPasteErr] = useState('');
    const [busy, setBusy] = useState(false);
    const [replaceExisting, setReplaceExisting] = useState(false);

    useEffect(() => {
        const onKey = (e) => {
            if (e.key === 'Escape') onClose?.();
        };
        if (open) document.addEventListener('keydown', onKey);
        return () => document.removeEventListener('keydown', onKey);
    }, [open, onClose]);

    useEffect(() => {
        if (!open) return;
        setWorldId(defaultWorldId && worlds?.includes(defaultWorldId) ? defaultWorldId : 'standalone');
        setTab('card');
        setFile(null);
        setPreview(null);
        setCardErr('');
        setPaste('');
        setPasteErr('');
        setBusy(false);
        setReplaceExisting(false);
    }, [open, defaultWorldId, worlds]);

    const worldOptions = useMemo(() => {
        const s = new Set((worlds || []).filter(Boolean));
        if (defaultWorldId && defaultWorldId.trim()) {
            s.add(defaultWorldId.trim());
        }
        return [...s].sort((a, b) => String(a).localeCompare(String(b))).map((w) => ({ label: w, value: w }));
    }, [worlds, defaultWorldId]);

    const runCardPreview = useCallback(
        async (f) => {
            setCardErr('');
            setPreview(null);
            if (!f) return;
            const fd = new FormData();
            fd.append('file', f);
            if (worldId) fd.append('world_id', worldId);
            const r = await fetch(`${base}/api/import/preview`, { method: 'POST', body: fd });
            const txt = await r.text();
            if (!r.ok) {
                try {
                    const j = JSON.parse(txt);
                    setCardErr(typeof j.detail === 'string' ? j.detail : txt);
                } catch {
                    setCardErr(txt || `HTTP ${r.status}`);
                }
                return;
            }
            try {
                setPreview(JSON.parse(txt));
            } catch {
                setCardErr('Invalid preview response');
            }
        },
        [base, worldId],
    );

    useEffect(() => {
        if (!open || !file) return;
        void runCardPreview(file);
    }, [worldId]);

    const onPickFile = (f) => {
        setFile(f || null);
        if (f) void runCardPreview(f);
    };

    const confirmCardImport = async () => {
        if (!file || busy) return;
        setBusy(true);
        setCardErr('');
        try {
            const fd = new FormData();
            fd.append('file', file);
            fd.append('world_id', worldId);
            if (replaceExisting) fd.append('overwrite', 'true');
            const r = await fetch(`${base}/api/import/card`, { method: 'POST', body: fd });
            const data = await r.json().catch(() => ({}));
            if (!r.ok || data.error) {
                let msg = data.error;
                if (!msg && data.detail) {
                    msg = typeof data.detail === 'string' ? data.detail : Array.isArray(data.detail) ? data.detail.map((x) => x.msg || JSON.stringify(x)).join(' ') : JSON.stringify(data.detail);
                }
                setCardErr(msg || `HTTP ${r.status}`);
                setBusy(false);
                return;
            }
            const wid = String(data.world_id || worldId);
            const cid = String(data.char_id || '');
            onImported?.({
                worldId: wid,
                charId: cid,
                name: data.name,
                reviewRequired: !!data.review_required,
                warnings: data.warnings || [],
            });
            onClose?.();
        } catch (e) {
            setCardErr(String(e));
        } finally {
            setBusy(false);
        }
    };

    const confirmPasteImport = async () => {
        const t = paste.trim();
        if (busy) return;
        setPasteErr('');
        if (!t || t.length < 20) {
            setPasteErr('Need at least 20 characters.');
            return;
        }
        setBusy(true);
        try {
            const r = await fetch(`${base}/api/import/plaintext`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ text: t, world_id: worldId }),
            });
            const data = await r.json().catch(() => ({}));
            if (!r.ok || data.error) {
                setPasteErr(typeof data.detail === 'string' ? data.detail : data.error || `HTTP ${r.status}`);
                setBusy(false);
                return;
            }
            const wid = String(data.world_id || worldId);
            const cid = String(data.char_id || '');
            onImported?.({ worldId: wid, charId: cid, name: data.name, reviewRequired: !!data.review_required });
            onClose?.();
        } catch (e) {
            setPasteErr(String(e));
        } finally {
            setBusy(false);
        }
    };

    if (!open) return null;

    const pv = preview?.preview || {};

    return (
        <div
            className="et-studio-import-overlay"
            role="dialog"
            aria-modal="true"
            aria-label="Import character"
        >
            <button type="button" className="et-studio-import-backdrop" onClick={() => !busy && onClose?.()} aria-label="Close" />
            <div className="et-studio-import-panel glass specular-edge">
                <div className="et-studio-import-panel__head">
                    <span className="et-studio-import-title">Import character</span>
                    <GhostButton type="button" disabled={busy} className="et-studio-import-close" onClick={() => onClose?.()}>
                        ×
                    </GhostButton>
                </div>
                <div className="et-studio-import-world">
                    <span className="et-studio-import-lbl">Target world</span>
                    <CustomSelect
                        value={worldId}
                        onChange={(v) => setWorldId(v || 'standalone')}
                        options={worldOptions}
                        searchable={worldOptions.length > 4}
                        sortOptions
                        searchPlaceholder="Search worlds…"
                    />
                </div>
                <div className="et-studio-import-tabs">
                    <GhostButton type="button" className={`et-studio-import-tab ${tab === 'card' ? 'active' : ''}`} onClick={() => setTab('card')}>
                        Upload card
                    </GhostButton>
                    <GhostButton type="button" className={`et-studio-import-tab ${tab === 'paste' ? 'active' : ''}`} onClick={() => setTab('paste')}>
                        Paste text
                    </GhostButton>
                </div>
                {tab === 'card' ? (
                    <div className="et-studio-import-body">
                        <label className="et-studio-import-drop">
                            <input
                                type="file"
                                accept=".png,.json,image/png,application/json"
                                disabled={busy}
                                className="et-studio-hidden-input"
                                onChange={(e) => onPickFile(e.target.files?.[0] || null)}
                            />
                            <span className="et-studio-import-drop__title">
                                {file ? file.name : 'Upload PNG or JSON card'}
                            </span>
                            <span className="et-studio-import-drop__hint">Click to choose a file</span>
                        </label>
                        {cardErr ? <p className="et-studio-import-err">{cardErr}</p> : null}
                        {preview ? (
                            <div className="et-studio-import-preview">
                                <div className="et-studio-import-preview__row">
                                    <span className="et-studio-import-meta">Name</span>
                                    <span>{pv.name || '-'}</span>
                                </div>
                                <div className="et-studio-import-preview__row">
                                    <span className="et-studio-import-meta">Format</span>
                                    <span>{[pv.spec, pv.spec_version].filter(Boolean).join(' ') || '-'}</span>
                                </div>
                                <div className="et-studio-import-preview__row">
                                    <span className="et-studio-import-meta">Destination</span>
                                    <span>{worldId || 'standalone'}</span>
                                </div>
                                <div className="et-studio-import-preview__row">
                                    <span className="et-studio-import-meta">Id</span>
                                    <span>{pv.planned_char_id || '-'}</span>
                                </div>
                                <div className="et-studio-import-preview__row">
                                    <span className="et-studio-import-meta">Lorebook</span>
                                    <span>{pv.lore_count ? `${pv.lore_count} entries` : 'none'}</span>
                                </div>
                                <div className="et-studio-import-preview__row">
                                    <span className="et-studio-import-meta">Portrait</span>
                                    <span>{pv.has_portrait ? 'PNG card art' : 'none'}</span>
                                </div>
                                {pv.alternate_greeting_count ? (
                                    <div className="et-studio-import-preview__row">
                                        <span className="et-studio-import-meta">Alternates</span>
                                        <span>{pv.alternate_greeting_count} mapped as optional scenarios</span>
                                    </div>
                                ) : null}
                                {pv.mapped_appearance ? (
                                    <p className="et-studio-import-snippet">{String(pv.mapped_appearance).slice(0, 220)}</p>
                                ) : null}
                                {Array.isArray(pv.empty_et_fields) && pv.empty_et_fields.length ? (
                                    <p className="et-studio-import-snippet">
                                        Empty ElephantTavern fields: {pv.empty_et_fields.join(', ')}
                                    </p>
                                ) : null}
                                {(pv.warnings || []).map((w) => (
                                    <p key={w} className="et-studio-import-err">{w}</p>
                                ))}
                                {pv.collision ? (
                                    <label className="et-studio-import-drop__hint">
                                        <input
                                            type="checkbox"
                                            checked={replaceExisting}
                                            onChange={(e) => setReplaceExisting(e.target.checked)}
                                        />
                                        {' '}
                                        Replace existing character `{pv.planned_char_id}`
                                    </label>
                                ) : null}
                            </div>
                        ) : null}
                        <PrimaryButton type="button" disabled={!file || busy} onClick={() => confirmCardImport()}>
                            {busy ? 'Importing…' : 'Import'}
                        </PrimaryButton>
                    </div>
                ) : (
                    <div className="et-studio-import-body">
                        <textarea
                            className="et-studio-import-paste"
                            rows={12}
                            disabled={busy}
                            placeholder="Paste character bio or wiki text…"
                            value={paste}
                            onChange={(e) => setPaste(e.target.value)}
                        />
                        {pasteErr ? <p className="et-studio-import-err">{pasteErr}</p> : null}
                        <PrimaryButton type="button" disabled={busy || paste.trim().length < 20} onClick={() => confirmPasteImport()}>
                            {busy ? 'Extracting character…' : 'Import'}
                        </PrimaryButton>
                    </div>
                )}
            </div>
        </div>
    );
}
