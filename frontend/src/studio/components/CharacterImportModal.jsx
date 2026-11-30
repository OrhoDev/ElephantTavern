import { useCallback, useEffect, useMemo, useState } from 'react';
import '../studio.css';
import GhostButton from '../../components/ui/GhostButton';
import PrimaryButton from '../../components/ui/PrimaryButton';
import ModalCloseButton from '../../components/ui/ModalCloseButton';
import CustomSelect from '../../components/ui/CustomSelect';
import StExtensionTry, { adoptAndActivate } from '../../home/StExtensionTry';
import { isHostBrowser } from '../../utils/pairToken';
import { ST_EXTENSION_HOST_ENABLED } from '../../utils/stExtensionHost';
import { useNarrowLayout } from '../../hooks/useNarrowLayout';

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

function countPhrase(n, one, many) {
    const v = Number(n) || 0;
    if (!v) return '';
    return `${v} ${v === 1 ? one : many}`;
}

function broughtLines(counts) {
    const c = counts || {};
    const lines = [
        countPhrase(c.cards, 'person', 'people'),
        countPhrase(c.chats, 'chat', 'chats'),
        countPhrase(c.lorebooks, 'lore book', 'lore books'),
        countPhrase(c.personas, 'persona', 'personas'),
    ].filter(Boolean);
    const skipped = Number(c.skipped) || 0;
    if (skipped) lines.push(countPhrase(skipped, 'file skipped', 'files skipped'));
    return lines;
}

function StayBehind({ heading, lines }) {
    const rows = Array.isArray(lines) ? lines.filter(Boolean) : [];
    if (!rows.length) return null;
    return (
        <div className="et-studio-import-receipt">
            <h3 className="et-studio-import-receipt__h">{heading}</h3>
            <ul className="et-studio-import-receipt__list">
                {rows.map((line, i) => (
                    <li key={`${i}-${line}`}>{line}</li>
                ))}
            </ul>
        </div>
    );
}

function worldIdOf(entry) {
    if (!entry) return '';
    if (typeof entry === 'string') return entry.trim();
    return String(entry.id || entry.world_id || '').trim();
}

function worldLabelOf(entry) {
    if (!entry) return '';
    if (typeof entry === 'string') return entry.trim();
    return String(entry.display_name || entry.name || entry.id || entry.world_id || '').trim();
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
    const [discovered, setDiscovered] = useState(null);
    const [extPaths, setExtPaths] = useState([]);
    const [result, setResult] = useState(null);

    const scan = async (nextPath) => {
        const folder = String(nextPath || path || '').trim();
        if (!folder) {
            setErr('Paste the path to data\\default-user (or pick a folder).');
            return;
        }
        setBusy(true);
        setErr('');
        try {
            const cardRes = await fetch(`${base}/api/import/st-scan`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ path: folder }),
            });
            const extRes = ST_EXTENSION_HOST_ENABLED
                ? await fetch(`${base}/api/extensions/st-discover`, {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ path: folder }),
                })
                : null;
            const data = await cardRes.json().catch(() => ({}));
            const extData = extRes ? await extRes.json().catch(() => ({})) : {};
            const found = extRes?.ok && Array.isArray(extData.extensions) ? extData.extensions : [];
            setDiscovered(found);
            if (!cardRes.ok) {
                setPreview(null);
                if (!found.length) {
                    setErr(typeof data.detail === 'string' ? data.detail : data.error || `HTTP ${cardRes.status}`);
                }
                setPath(folder);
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
            if (ST_EXTENSION_HOST_ENABLED && extPaths.length) {
                const loaded = await adoptAndActivate(extPaths);
                if (!loaded.ok) {
                    setErr(loaded.error || 'Folder imported. Extensions did not load.');
                    setResult(data);
                    onImportedFolder?.(data);
                    return;
                }
            }
            setResult(data);
            onImportedFolder?.(data);
        } catch (e) {
            setErr(String(e.message || e));
        } finally {
            setBusy(false);
        }
    };

    const counts = preview?.counts || {};
    const behind = Array.isArray(preview?.left_behind) ? preview.left_behind : [];
    if (result) {
        const came = broughtLines(result.counts);
        const stayed = Array.isArray(result.left_behind) && result.left_behind.length
            ? result.left_behind
            : (result.loss ? [result.loss] : behind);
        return (
            <div className="et-studio-import-body">
                {err ? <p className="et-studio-import-err">{err}</p> : null}
                <div className="et-studio-import-receipt">
                    <h3 className="et-studio-import-receipt__h">Came in</h3>
                    <ul className="et-studio-import-receipt__list">
                        {(came.length ? came : ['Nothing new was copied.']).map((line) => (
                            <li key={line}>{line}</li>
                        ))}
                    </ul>
                </div>
                <StayBehind heading="Stayed behind" lines={stayed} />
                <PrimaryButton type="button" onClick={() => onClose?.()}>Done</PrimaryButton>
            </div>
        );
    }
    return (
        <div className="et-studio-import-body">
            <div className="et-studio-import-folder-pick">
                <label className="et-studio-import-lbl" htmlFor="et-st-folder-path">Folder path</label>
                <input
                    id="et-st-folder-path"
                    className="et-studio-input"
                    value={path}
                    disabled={busy}
                    placeholder="C:\SillyTavern\data\default-user"
                    onChange={(e) => setPath(e.target.value)}
                />
                <div className="et-studio-import-actions">
                    <GhostButton type="button" disabled={busy} onClick={() => browse()}>Browse…</GhostButton>
                    <GhostButton type="button" disabled={busy || !path.trim()} onClick={() => scan()}>Scan</GhostButton>
                </div>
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
                </div>
            ) : null}
            {behind.length ? <StayBehind heading="Stays behind" lines={behind} /> : null}
            {ST_EXTENSION_HOST_ENABLED ? (
                <StExtensionTry
                    variant="scan"
                    discovered={discovered}
                    busy={busy}
                    onSelectionChange={setExtPaths}
                />
            ) : null}
            <PrimaryButton type="button" disabled={busy || !preview} onClick={() => runImport()}>
                {busy ? 'Working…' : 'Import folder'}
            </PrimaryButton>
        </div>
    );
}

function ExtensionImportTab({ base, busy, setBusy }) {
    const [path, setPath] = useState('');
    const [discovered, setDiscovered] = useState(null);
    const [err, setErr] = useState('');

    const scan = async (nextPath) => {
        const folder = String(nextPath || path || '').trim();
        if (!folder) {
            setErr('Pick a folder first.');
            return;
        }
        setBusy(true);
        setErr('');
        try {
            const r = await fetch(`${base}/api/extensions/st-discover`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ path: folder }),
            });
            const data = await r.json().catch(() => ({}));
            if (!r.ok) {
                setErr(typeof data.detail === 'string' ? data.detail : data.error || `HTTP ${r.status}`);
                setDiscovered([]);
                return;
            }
            setPath(data.source || folder);
            setDiscovered(Array.isArray(data.extensions) ? data.extensions : []);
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
                setErr(typeof data.detail === 'string' ? data.detail : 'Could not open a folder dialog.');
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

    return (
        <div className="et-studio-import-body">
            <div className="et-studio-import-folder-pick">
                <label className="et-studio-import-lbl" htmlFor="et-st-ext-folder">Folder</label>
                <input
                    id="et-st-ext-folder"
                    className="et-studio-input"
                    value={path}
                    disabled={busy}
                    placeholder="C:\SillyTavern"
                    onChange={(e) => setPath(e.target.value)}
                />
                <div className="et-studio-import-actions">
                    <GhostButton type="button" disabled={busy} onClick={() => browse()}>Browse…</GhostButton>
                    <GhostButton type="button" disabled={busy || !path.trim()} onClick={() => scan()}>Scan</GhostButton>
                </div>
            </div>
            {err ? <p className="et-studio-import-err">{err}</p> : null}
            <StExtensionTry discovered={discovered} busy={busy} />
        </div>
    );
}

function ObsidianVaultTab({ base, worldId, busy, setBusy, onImportedFolder, onClose }) {
    const [path, setPath] = useState('');
    const [preview, setPreview] = useState(null);
    const [err, setErr] = useState('');

    const scan = async (nextPath) => {
        const folder = String(nextPath || path || '').trim();
        if (!folder) {
            setErr('Paste the path to the vault folder.');
            return;
        }
        setBusy(true);
        setErr('');
        try {
            const r = await fetch(`${base}/api/import/obsidian-scan`, {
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
            const r = await fetch(`${base}/api/import/obsidian-import`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ path, world_id: worldId }),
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

    const count = preview?.counts?.notes || 0;
    return (
        <div className="et-studio-import-body">
            <div className="et-studio-import-folder-pick">
                <label className="et-studio-import-lbl" htmlFor="et-obsidian-path">Vault folder</label>
                <input
                    id="et-obsidian-path"
                    className="et-studio-input"
                    value={path}
                    disabled={busy}
                    placeholder="C:\Users\me\Documents\MyVault"
                    onChange={(e) => setPath(e.target.value)}
                />
                <div className="et-studio-import-actions">
                    <GhostButton type="button" disabled={busy} onClick={() => browse()}>Browse…</GhostButton>
                    <GhostButton type="button" disabled={busy || !path.trim()} onClick={() => scan()}>Scan</GhostButton>
                </div>
            </div>
            {err ? <p className="et-studio-import-err">{err}</p> : null}
            {preview ? (
                <p className="et-studio-import-lbl">
                    {count} note{count === 1 ? '' : 's'}
                    {preview.truncated ? ' (first 400)' : ''}
                </p>
            ) : null}
            <PrimaryButton type="button" disabled={busy || !preview} onClick={() => runImport()}>
                {busy ? 'Working…' : 'Import vault'}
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
    const narrow = useNarrowLayout();
    const pcHostImports = isHostBrowser() && !narrow;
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
    const [chatReceipt, setChatReceipt] = useState(null);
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
        setWorldId('standalone');
        const allowed = new Set(
            pcHostImports
                ? ['chat', 'paste', 'card', 'st', 'obsidian', ...(ST_EXTENSION_HOST_ENABLED ? ['ext'] : [])]
                : ['chat', 'paste', 'card'],
        );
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
    }, [open, initialFile, initialTab, pcHostImports]);

    const worldOptions = useMemo(() => {
        const extras = [];
        const seen = new Set();
        for (const w of worlds || []) {
            const id = worldIdOf(w);
            if (!id || id === 'standalone' || seen.has(id)) continue;
            seen.add(id);
            extras.push({ label: worldLabelOf(w) || id, value: id });
        }
        extras.sort((a, b) => String(a.label).localeCompare(String(b.label)));
        return [{ label: 'None', value: 'standalone' }, ...extras];
    }, [worlds]);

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
            setChatReceipt(data);
            onImportedChat?.(data);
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
                {tab !== 'chat' && tab !== 'ext' ? (
                    <div className="et-studio-import-world">
                        <span className="et-studio-import-lbl">Also add to a world</span>
                        <CustomSelect
                            value={worldId}
                            onChange={(v) => setWorldId(v || 'standalone')}
                            options={worldOptions}
                            placeholder="None"
                            searchable={worldOptions.length > 5}
                            searchPlaceholder="Search worlds…"
                        />
                    </div>
                ) : null}
                <div className="et-studio-import-tabs" role="tablist" aria-label="Import">
                    <button
                        type="button"
                        role="tab"
                        aria-selected={tab === 'card'}
                        className={`et-studio-import-tab et-btn${tab === 'card' ? ' active' : ''}`}
                        onClick={() => setTab('card')}
                    >
                        Upload card
                    </button>
                    <button
                        type="button"
                        role="tab"
                        aria-selected={tab === 'chat'}
                        className={`et-studio-import-tab et-btn${tab === 'chat' ? ' active' : ''}`}
                        onClick={() => setTab('chat')}
                    >
                        Import chat
                    </button>
                    <button
                        type="button"
                        role="tab"
                        aria-selected={tab === 'paste'}
                        className={`et-studio-import-tab et-btn${tab === 'paste' ? ' active' : ''}`}
                        onClick={() => setTab('paste')}
                    >
                        Paste text
                    </button>
                    {pcHostImports ? (
                        <button
                            type="button"
                            role="tab"
                            aria-selected={tab === 'st'}
                            className={`et-studio-import-tab et-btn${tab === 'st' ? ' active' : ''}`}
                            onClick={() => setTab('st')}
                        >
                            SillyTavern folder
                        </button>
                    ) : null}
                    {pcHostImports && ST_EXTENSION_HOST_ENABLED ? (
                        <button
                            type="button"
                            role="tab"
                            aria-selected={tab === 'ext'}
                            className={`et-studio-import-tab et-btn${tab === 'ext' ? ' active' : ''}`}
                            onClick={() => setTab('ext')}
                        >
                            Extensions
                        </button>
                    ) : null}
                    {pcHostImports ? (
                        <button
                            type="button"
                            role="tab"
                            aria-selected={tab === 'obsidian'}
                            className={`et-studio-import-tab et-btn${tab === 'obsidian' ? ' active' : ''}`}
                            onClick={() => setTab('obsidian')}
                        >
                            Obsidian vault
                        </button>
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
                                    <label>
                                        <input
                                            type="checkbox"
                                            checked={replaceExisting}
                                            onChange={(e) => setReplaceExisting(e.target.checked)}
                                        />
                                        {' '}
                                        Replace existing `{pv.planned_char_id}`
                                    </label>
                                ) : null}
                            </div>
                        ) : null}
                        <PrimaryButton type="button" disabled={!file || busy} onClick={() => confirmCardImport()}>
                            {busy ? 'Importing…' : 'Import'}
                        </PrimaryButton>
                    </div>
                ) : tab === 'chat' && chatReceipt ? (
                    <div className="et-studio-import-body">
                        <div className="et-studio-import-receipt">
                            <h3 className="et-studio-import-receipt__h">Came in</h3>
                            <ul className="et-studio-import-receipt__list">
                                <li>
                                    {countPhrase(Array.isArray(chatReceipt.sessions) ? chatReceipt.sessions.length : 0, 'chat', 'chats') || 'Nothing new was copied.'}
                                </li>
                            </ul>
                        </div>
                        <StayBehind
                            heading="Stayed behind"
                            lines={
                                chatReceipt.format === 'st_jsonl'
                                    ? [
                                        'Swipes, regex, and scripts in this file stayed behind. They do not run.',
                                        'Inventory, health, and location stay as they are. The log does not set them.',
                                    ]
                                    : [
                                        'Inventory, health, and location stay as they are. The log does not set them.',
                                    ]
                            }
                        />
                        <PrimaryButton type="button" onClick={() => onClose?.()}>Done</PrimaryButton>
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
                        </label>
                        {chatErr ? <p className="et-studio-import-err">{chatErr}</p> : null}
                        {chatPreview ? (
                            <div className="et-studio-import-preview">
                                <div className="et-studio-import-preview__row">
                                    <span className="et-studio-import-meta">Format</span>
                                    <span>{chatFormatLabel(chatPreview.format)}</span>
                                </div>
                                <StayBehind
                                    heading="Stays behind"
                                    lines={
                                        chatPreview.format === 'st_jsonl'
                                            ? [
                                                'Swipes, regex, and scripts in this file stay behind. They do not run.',
                                                'Inventory, health, and location stay as they are. The log does not set them.',
                                            ]
                                            : [
                                                'Inventory, health, and location stay as they are. The log does not set them.',
                                            ]
                                    }
                                />
                                {chatPreview.needs_selection ? (
                                    <p className="et-studio-import-lbl">
                                        {chatPreview.archive_chat_count || chatRows.length} chats. Select up to {MAX_CHAT_IMPORT}.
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
                ) : tab === 'ext' ? (
                    <ExtensionImportTab base={base} busy={busy} setBusy={setBusy} />
                ) : tab === 'obsidian' ? (
                    <ObsidianVaultTab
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
