import { useCallback, useEffect, useMemo, useState } from 'react';
import '../studio.css';
import GhostButton from '../../components/ui/GhostButton';
import PrimaryButton from '../../components/ui/PrimaryButton';
import ModalCloseButton from '../../components/ui/ModalCloseButton';
import CustomSelect from '../../components/ui/CustomSelect';
import { isHostBrowser } from '../../utils/pairToken';

function chatFormatLabel(fmt) {
    if (fmt === 'cai_tools') return 'CAI Tools JSON';
    if (fmt === 'cai_gdpr') return 'Character.AI GDPR ZIP';
    if (fmt === 'st_jsonl') return 'Chub / SillyTavern JSONL';
    if (fmt === 'janitor') return 'Janitor JSON';
    if (fmt === 'backyard') return 'Backyard ChatItems';
    if (fmt === 'byaf') return 'Backyard .byaf';
    if (fmt === 'generic_chat') return 'Janitor / OpenAI-style JSON';
    if (fmt === 'et_session') return 'ElephantTavern session';
    return fmt || 'Chat';
}

const MAX_CHAT_IMPORT = 40;

function worldIdOf(entry) {
    if (!entry) return '';
    if (typeof entry === 'string') return entry.trim();
    return String(entry.id || entry.world_id || '').trim();
}

function StFolderImportTab({ base, worldId, busy, setBusy, onImportedFolder, onClose }) {
    const [path, setPath] = useState('');
    const [preview, setPreview] = useState(null);
    const [err, setErr] = useState('');
    const [include, setInclude] = useState({
        cards: true,
        chats: true,
        lorebooks: true,
        personas: true,
    });
    const [collision, setCollision] = useState('rename');

    const scan = async (nextPath) => {
        const folder = String(nextPath || path || '').trim();
        if (!folder) {
            setErr('Paste the path to data\\default-user (or pick a folder).');
            return;
        }
        setBusy(true);
        setErr('');
        try {
            const r = await fetch(`${base}/api/import/st-scan`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ path: folder }),
            });
            const data = await r.json().catch(() => ({}));
            if (!r.ok) {
                setErr(typeof data.detail === 'string' ? data.detail : data.error || `HTTP ${r.status}`);
                setPreview(null);
                return;
            }
            setPath(data.root || folder);
            setPreview(data);
        } catch (e) {
            setErr(String(e.message || e));
        } finally {
            setBusy(false);
        }
    };

    const browse = async () => {
        setErr('');
        try {
            const r = await fetch(`${base}/api/import/st-browse`, { method: 'POST' });
            const data = await r.json().catch(() => ({}));
            if (!r.ok) {
                setErr(typeof data.detail === 'string' ? data.detail : 'Could not open a folder dialog. Paste the path instead.');
                return;
            }
            if (data.path) {
                setPath(data.path);
                await scan(data.path);
            }
        } catch (e) {
            setErr(String(e.message || e));
        }
    };

    const runImport = async () => {
        if (!path || busy) return;
        setBusy(true);
        setErr('');
        try {
            const r = await fetch(`${base}/api/import/st-import`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({
                    path,
                    world_id: worldId,
                    collision,
                    include,
                }),
            });
            const data = await r.json().catch(() => ({}));
            if (!r.ok) {
                setErr(typeof data.detail === 'string' ? data.detail : data.error || `HTTP ${r.status}`);
                return;
            }
            onImportedFolder?.(data);
            onClose?.();
        } catch (e) {
            setErr(String(e.message || e));
        } finally {
            setBusy(false);
        }
    };

    const counts = preview?.counts || {};
    return (
        <div className="et-studio-import-body">
            <p className="et-studio-import-drop__hint">
                Point at SillyTavern&apos;s data folder on this computer (usually data\default-user). We scan in place so cards are not uploaded through the browser.
            </p>
            <label className="et-studio-import-lbl" htmlFor="et-st-folder-path">Folder path</label>
            <input
                id="et-st-folder-path"
                className="et-studio-input"
                value={path}
                disabled={busy}
                placeholder="C:\SillyTavern\data\default-user"
                onChange={(e) => setPath(e.target.value)}
            />
            <div className="et-studio-import-preview__row">
                <GhostButton type="button" disabled={busy} onClick={() => browse()}>Browse…</GhostButton>
                <GhostButton type="button" disabled={busy || !path.trim()} onClick={() => scan()}>Scan</GhostButton>
            </div>
            {err ? <p className="et-studio-import-err">{err}</p> : null}
            {preview ? (
                <div className="et-studio-import-preview">
                    <label>
                        <input type="checkbox" checked={include.cards} onChange={(e) => setInclude((s) => ({ ...s, cards: e.target.checked }))} />
                        {' '}Cards ({counts.cards || 0})
                    </label>
                    <label>
                        <input type="checkbox" checked={include.chats} onChange={(e) => setInclude((s) => ({ ...s, chats: e.target.checked }))} />
                        {' '}Chats ({counts.chats || 0})
                    </label>
                    <label>
                        <input type="checkbox" checked={include.lorebooks} onChange={(e) => setInclude((s) => ({ ...s, lorebooks: e.target.checked }))} />
                        {' '}Lorebooks ({counts.lorebooks || 0})
                    </label>
                    <label>
                        <input type="checkbox" checked={include.personas} onChange={(e) => setInclude((s) => ({ ...s, personas: e.target.checked }))} />
                        {' '}Personas ({counts.personas || 0})
                    </label>
                    <label className="et-studio-import-lbl" htmlFor="et-st-collision">If something already exists</label>
                    <CustomSelect
                        value={collision}
                        onChange={setCollision}
                        options={[
                            { value: 'rename', label: 'Rename the new one' },
                            { value: 'skip', label: 'Skip' },
                            { value: 'overwrite', label: 'Overwrite' },
                        ]}
                    />
                    <p className="et-studio-import-drop__hint">{preview.loss}</p>
                </div>
            ) : null}
            <PrimaryButton type="button" disabled={busy || !preview} onClick={() => runImport()}>
                {busy ? 'Working…' : 'Import folder'}
            </PrimaryButton>
        </div>
    );
}

export default function CharacterImportModal({
    apiBase,
    open,
    onClose,
    defaultWorldId,
    worlds,
    onImported,
    onImportedChat,
    onImportedFolder,
    initialFile = null,
    initialTab = '',
}) {
    const base = apiBase.replace(/\/$/, '');
    const [tab, setTab] = useState('card');
    const [worldId, setWorldId] = useState('standalone');
    const [file, setFile] = useState(null);
    const [preview, setPreview] = useState(null);
    const [cardErr, setCardErr] = useState('');
    const [paste, setPaste] = useState('');
    const [pasteErr, setPasteErr] = useState('');
    const [chatFile, setChatFile] = useState(null);
    const [chatPreview, setChatPreview] = useState(null);
    const [chatErr, setChatErr] = useState('');
    const [chatSelected, setChatSelected] = useState([]);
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
        setWorldId(defaultWorldId && String(defaultWorldId).trim() ? String(defaultWorldId).trim() : 'standalone');
        const allowed = new Set(['chat', 'paste', 'card', 'st']);
        const startTab = allowed.has(initialTab) ? initialTab : 'card';
        setTab(startTab);
        setFile(startTab === 'card' ? initialFile : null);
        setPreview(null);
        setCardErr('');
        setPaste('');
        setPasteErr('');
        setChatFile(startTab === 'chat' ? initialFile : null);
        setChatPreview(null);
        setChatErr('');
        setChatSelected([]);
        setBusy(false);
        setReplaceExisting(false);
    }, [open, defaultWorldId, initialFile, initialTab]);

    const worldOptions = useMemo(() => {
        const s = new Set();
        for (const w of worlds || []) {
            const id = worldIdOf(w);
            if (id) s.add(id);
        }
        if (defaultWorldId && String(defaultWorldId).trim()) {
            s.add(String(defaultWorldId).trim());
        }
        s.add('standalone');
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

    const runChatPreview = useCallback(
        async (f) => {
            setChatErr('');
            setChatPreview(null);
            if (!f) return;
            const fd = new FormData();
            fd.append('file', f);
            const r = await fetch(`${base}/api/import/chat/preview`, { method: 'POST', body: fd });
            const data = await r.json().catch(() => ({}));
            if (!r.ok || data.error) {
                const detail = data.detail;
                setChatErr(typeof detail === 'string' ? detail : data.error || `HTTP ${r.status}`);
                setChatSelected([]);
                return;
            }
            setChatPreview(data);
            const rows = Array.isArray(data.chats) ? data.chats : [];
            if (data.needs_selection) {
                setChatSelected([]);
            } else {
                setChatSelected(rows.map((c, i) => (Number.isInteger(c.index) ? c.index : i)));
            }
        },
        [base],
    );

    useEffect(() => {
        if (!open || !file) return;
        void runCardPreview(file);
    }, [worldId]);

    useEffect(() => {
        if (!open || tab !== 'card' || !file) return;
        void runCardPreview(file);
    }, [open, tab, file, runCardPreview]);

    useEffect(() => {
        if (!open || tab !== 'chat' || !chatFile) return;
        void runChatPreview(chatFile);
    }, [open, tab, chatFile, runChatPreview]);

    const onPickFile = (f) => {
        setFile(f || null);
        if (f) void runCardPreview(f);
    };

    const onPickChatFile = (f) => {
        setChatFile(f || null);
        if (f) void runChatPreview(f);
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

    const confirmChatImport = async () => {
        if (!chatFile || busy) return;
        if (chatPreview) {
            const rows = Array.isArray(chatPreview.chats) ? chatPreview.chats : [];
            if (rows.length && chatSelected.length === 0) {
                setChatErr(
                    chatPreview.needs_selection
                        ? `This archive has ${chatPreview.archive_chat_count || rows.length} chats. Select which ones to import (up to ${MAX_CHAT_IMPORT}), or confirm the first ${MAX_CHAT_IMPORT}.`
                        : 'Select at least one chat to import.',
                );
                return;
            }
        }
        setBusy(true);
        setChatErr('');
        try {
            const fd = new FormData();
            fd.append('file', chatFile);
            if (chatSelected.length) {
                fd.append('selected_indices', JSON.stringify(chatSelected.slice(0, MAX_CHAT_IMPORT)));
            }
            const r = await fetch(`${base}/api/import/chat`, { method: 'POST', body: fd });
            const data = await r.json().catch(() => ({}));
            if (!r.ok || data.error) {
                const detail = data.detail;
                setChatErr(typeof detail === 'string' ? detail : data.error || `HTTP ${r.status}`);
                setBusy(false);
                return;
            }
            onImportedChat?.(data);
            onClose?.();
        } catch (e) {
            setChatErr(String(e));
        } finally {
            setBusy(false);
        }
    };

    if (!open) return null;

    const pv = preview?.preview || {};
    const chatRows = Array.isArray(chatPreview?.chats) ? chatPreview.chats : [];
    const chatIdxOf = (c, i) => (Number.isInteger(c?.index) ? c.index : i);
    const toggleChatIdx = (idx) => {
        setChatSelected((prev) => {
            if (prev.includes(idx)) return prev.filter((x) => x !== idx);
            if (prev.length >= MAX_CHAT_IMPORT) return prev;
            return [...prev, idx];
        });
    };
    const selectFirstChats = () => {
        setChatSelected(chatRows.slice(0, MAX_CHAT_IMPORT).map((c, i) => chatIdxOf(c, i)));
    };
    const chatImportBlocked = !chatFile || busy || (chatPreview && chatRows.length > 0 && chatSelected.length === 0);

    return (
        <div
            className="et-studio-import-overlay"
            role="dialog"
            aria-modal="true"
            aria-label="Import"
        >
            <button type="button" className="et-studio-import-backdrop" onClick={() => !busy && onClose?.()} aria-label="Close" />
            <div className="et-studio-import-panel glass specular-edge">
                <div className="et-studio-import-panel__head">
                    <span className="et-studio-import-title">Import</span>
                    <ModalCloseButton disabled={busy} className="et-studio-import-close" onClick={() => onClose?.()} />
                </div>
                {tab !== 'chat' ? (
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
                ) : null}
                <div className="et-studio-import-tabs">
                    <GhostButton type="button" className={`et-studio-import-tab ${tab === 'card' ? 'active' : ''}`} onClick={() => setTab('card')}>
                        Upload card
                    </GhostButton>
                    <GhostButton type="button" className={`et-studio-import-tab ${tab === 'chat' ? 'active' : ''}`} onClick={() => setTab('chat')}>
                        Import chat
                    </GhostButton>
                    <GhostButton type="button" className={`et-studio-import-tab ${tab === 'paste' ? 'active' : ''}`} onClick={() => setTab('paste')}>
                        Paste text
                    </GhostButton>
                    {isHostBrowser() ? (
                        <GhostButton type="button" className={`et-studio-import-tab ${tab === 'st' ? 'active' : ''}`} onClick={() => setTab('st')}>
                            SillyTavern folder
                        </GhostButton>
                    ) : null}
                </div>
                {tab === 'card' ? (
                    <div className="et-studio-import-body">
                        <label
                            className="et-studio-import-drop"
                            onDragOver={(e) => {
                                e.preventDefault();
                                e.stopPropagation();
                            }}
                            onDrop={(e) => {
                                e.preventDefault();
                                e.stopPropagation();
                                const f = e.dataTransfer?.files?.[0];
                                if (f) onPickFile(f);
                            }}
                        >
                            <input
                                type="file"
                                accept=".png,.json,image/png,application/json"
                                disabled={busy}
                                className="et-studio-hidden-input"
                                onChange={(e) => onPickFile(e.target.files?.[0] || null)}
                            />
                            <span className="et-studio-import-drop__title">
                                {file ? file.name : 'Drop a PNG or JSON card'}
                            </span>
                            <span className="et-studio-import-drop__hint">PNG or JSON card</span>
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
                ) : tab === 'chat' ? (
                    <div className="et-studio-import-body">
                        <label
                            className="et-studio-import-drop"
                            onDragOver={(e) => {
                                e.preventDefault();
                                e.stopPropagation();
                            }}
                            onDrop={(e) => {
                                e.preventDefault();
                                e.stopPropagation();
                                const f = e.dataTransfer?.files?.[0];
                                if (f) onPickChatFile(f);
                            }}
                        >
                            <input
                                type="file"
                                accept=".jsonl,.json,.txt,.md,.zip,.byaf,application/json,text/plain,application/zip"
                                disabled={busy}
                                className="et-studio-hidden-input"
                                onChange={(e) => onPickChatFile(e.target.files?.[0] || null)}
                            />
                            <span className="et-studio-import-drop__title">
                                {chatFile ? chatFile.name : 'Drop a chat export'}
                            </span>
                            <span className="et-studio-import-drop__hint">
                                SillyTavern / Chub JSONL, C.ai (CAI Tools or GDPR zip), Janitor JSON, Backyard ChatItems or .byaf, OpenAI/ChatGPT JSON, or a Name: transcript
                            </span>
                        </label>
                        {chatErr ? <p className="et-studio-import-err">{chatErr}</p> : null}
                        {chatPreview ? (
                            <div className="et-studio-import-preview">
                                <div className="et-studio-import-preview__row">
                                    <span className="et-studio-import-meta">Format</span>
                                    <span>{chatFormatLabel(chatPreview.format)}</span>
                                </div>
                                {chatPreview.needs_selection ? (
                                    <p className="et-studio-import-drop__hint">
                                        {chatPreview.archive_chat_count || chatRows.length} chats in this archive. Select which to import (up to {MAX_CHAT_IMPORT}). Import will not silently take the first {MAX_CHAT_IMPORT}.
                                    </p>
                                ) : null}
                                {chatRows.length > 1 || chatPreview.needs_selection ? (
                                    <div className="et-studio-import-preview__row">
                                        <GhostButton type="button" disabled={busy} onClick={selectFirstChats}>
                                            {chatRows.length > MAX_CHAT_IMPORT || chatPreview.needs_selection
                                                ? `Select first ${MAX_CHAT_IMPORT}`
                                                : 'Select all'}
                                        </GhostButton>
                                    </div>
                                ) : null}
                                {chatRows.map((c, i) => {
                                    const idx = chatIdxOf(c, i);
                                    const checked = chatSelected.includes(idx);
                                    return (
                                        <label key={`${idx}-${c.title || c.character_name || i}`} className="et-studio-import-pick">
                                            <input
                                                type="checkbox"
                                                checked={checked}
                                                disabled={busy || (!checked && chatSelected.length >= MAX_CHAT_IMPORT)}
                                                onChange={() => toggleChatIdx(idx)}
                                            />
                                            <span className="et-studio-import-meta">{c.character_name || 'Chat'}</span>
                                            <span>{c.title || 'Imported chat'} · {c.message_count || 0} messages</span>
                                        </label>
                                    );
                                })}
                            </div>
                        ) : null}
                        <PrimaryButton type="button" disabled={chatImportBlocked} onClick={() => confirmChatImport()}>
                            {busy ? 'Importing…' : 'Import chats'}
                        </PrimaryButton>
                    </div>
                ) : tab === 'st' ? (
                    <StFolderImportTab
                        base={base}
                        worldId={worldId}
                        busy={busy}
                        setBusy={setBusy}
                        onImportedFolder={onImportedFolder}
                        onClose={onClose}
                    />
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
