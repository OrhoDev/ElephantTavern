import { useEffect, useState } from 'react';
import GhostButton from '../components/ui/GhostButton';
import { ST_EXTENSION_HOST_ENABLED } from '../utils/stExtensionHost';

const WHERE = [
    [/colorizer|dialogue-color/i, 'Play, on quoted speech'],
    [/inputhistory|input history/i, 'Play, on the message box'],
    [/continue/i, 'Play, on each message'],
    [/messageaction|message action/i, 'Play, on each message'],
    [/repetition/i, 'Play, as a slash command'],
    [/summar|qvink|memory/i, 'the next Play turn'],
    [/character-creator|character creator/i, 'Studio, not this page'],
];

function whereUsed(item) {
    const key = `${item?.display_name || ''} ${item?.name || ''}`;
    for (const [re, place] of WHERE) {
        if (re.test(key)) return place;
    }
    return '';
}

const SKELETON_SLOTS = [
    'summarize_container',
    'vectors_container',
    'regex_container',
    'qr--settings',
    'extensions_settings',
    'extensions_settings2',
    'extensionsMenu',
];

const SETTINGS_SLOTS = [
    'extensions_settings',
    'extensions_settings2',
    'extensionsMenu',
    'summarize_container',
];

const importedNames = (typeof window !== 'undefined' && (window.__etStImportedExts || (window.__etStImportedExts = new Set())))
    || new Set();
let bootPromise = typeof window !== 'undefined' ? (window.__etStExtBoot || null) : null;

function appReadyAlreadyEmitted() {
    return Boolean(typeof window !== 'undefined' && window.__etStAppReadyEmitted);
}

function ensureMountSlots() {
    const mount = document.getElementById('et-st-extension-mount');
    if (!mount || typeof document === 'undefined') return;
    for (const id of SKELETON_SLOTS) {
        if (!document.getElementById(id)) {
            const slot = document.createElement('div');
            slot.id = id;
            mount.appendChild(slot);
        }
    }
    if (!document.getElementById('form_create')) {
        const form = document.createElement('form');
        form.id = 'form_create';
        form.hidden = true;
        const input = document.createElement('input');
        input.id = 'avatar_url_pole';
        form.appendChild(input);
        mount.appendChild(form);
    }
    if (!document.getElementById('user_avatar_block')) {
        const block = document.createElement('div');
        block.id = 'user_avatar_block';
        block.hidden = true;
        mount.appendChild(block);
    }
    if (!document.getElementById('message_template')) {
        const template = document.createElement('div');
        template.id = 'message_template';
        template.hidden = true;
        template.innerHTML = '<div class="mes"><div class="mes_block"><div class="ch_name"><span class="name_text"></span></div></div></div>';
        mount.appendChild(template);
    }
    const realChat = document.querySelector('#chat.scroll-host');
    const placeholder = document.querySelector('#chat[data-et-st-chat-placeholder]');
    if (realChat && placeholder && placeholder !== realChat) placeholder.remove();
    else if (!document.getElementById('chat')) {
        const chat = document.createElement('div');
        chat.id = 'chat';
        chat.hidden = true;
        chat.dataset.etStChatPlaceholder = '1';
        mount.appendChild(chat);
    }
}

function clearSettingsSlots() {
    ensureMountSlots();
    for (const id of SETTINGS_SLOTS) {
        document.getElementById(id)?.replaceChildren();
    }
}

function settingsSlots() {
    return SETTINGS_SLOTS.map((id) => document.getElementById(id)).filter(Boolean);
}

function drawerContent(drawer) {
    return drawer.querySelector('.inline-drawer-content, .drawer-content') || drawer;
}

function findDrawer(node) {
    if (!node || node.nodeType !== 1) return null;
    if (node.classList.contains('inline-drawer') || node.classList.contains('drawer')) return node;
    return node.querySelector('.inline-drawer, .drawer');
}

function dedupeExtensionDrawers() {
    const seen = new Set();
    document.querySelectorAll('#et-st-extension-mount .inline-drawer').forEach((drawer) => {
        const title = (drawer.querySelector('.inline-drawer-toggle')?.textContent || '')
            .replace(/\s+/g, ' ')
            .trim();
        if (!title) return;
        if (seen.has(title)) {
            const shell = drawer.parentElement;
            drawer.remove();
            if (shell && shell.childElementCount === 0 && shell.id !== 'et-st-extension-mount') shell.remove();
            return;
        }
        seen.add(title);
    });
}

function slotSnapshots() {
    const snap = new Map();
    settingsSlots().forEach((slot) => {
        snap.set(slot.id, new Set(slot.childNodes));
    });
    return snap;
}

function foldNewNodes(before) {
    let drawer = null;
    const strays = [];
    settingsSlots().forEach((slot) => {
        const known = before.get(slot.id) || new Set();
        [...slot.childNodes].forEach((node) => {
            if (known.has(node)) return;
            const found = findDrawer(node);
            if (found) drawer = found;
            else if (node.nodeType === 1) strays.push(node);
        });
    });
    if (!drawer) return;
    const content = drawerContent(drawer);
    strays.forEach((node) => {
        if (!drawer.contains(node)) content.appendChild(node);
    });
}

function foldStraySettings() {
    settingsSlots().forEach((slot) => {
        [...slot.children].forEach((node) => {
            if (findDrawer(node)) return;
            const next = node.nextElementSibling;
            const prev = node.previousElementSibling;
            const neighbor = findDrawer(next) ? next : (findDrawer(prev) ? prev : null);
            const drawer = findDrawer(neighbor);
            if (!drawer || drawer.contains(node)) return;
            drawerContent(drawer).appendChild(node);
        });
    });
}

function closeFreshDrawers() {
    document.querySelectorAll('#et-st-extension-mount .inline-drawer').forEach((drawer) => {
        if (drawer.dataset.etFoldReady === '1') return;
        drawer.dataset.etFoldReady = '1';
        drawer.classList.add('closed');
        drawer.classList.remove('open');
        const content = drawer.querySelector('.inline-drawer-content, .drawer-content');
        if (content) content.hidden = true;
    });
}

function hideUnusableExtensionActions() {
    const root = document.getElementById('et-st-extension-mount');
    if (!root) return;
    root.querySelectorAll('.inline-drawer-content .menu_button').forEach((el) => {
        el.hidden = true;
    });
    root.querySelectorAll('#connection_profile, #profile').forEach((el) => {
        const row = el.closest('tr, .flex-container') || el;
        row.hidden = true;
    });
    root.querySelectorAll('h4, h3').forEach((heading) => {
        if (/configuration profiles/i.test(heading.textContent || '')) heading.hidden = true;
    });
    root.querySelectorAll('.inline-drawer-content .flex-container, .inline-drawer-content tr').forEach((row) => {
        const visible = [...row.children].some((child) => {
            if (child.hidden) return false;
            const style = window.getComputedStyle(child);
            return style.display !== 'none' && style.visibility !== 'hidden';
        });
        if (!visible) row.hidden = true;
    });
}

function settleExtensionChrome() {
    dedupeExtensionDrawers();
    foldStraySettings();
    closeFreshDrawers();
    hideUnusableExtensionActions();
}

async function emitAppReadyOnce() {
    if (appReadyAlreadyEmitted()) return;
    if (typeof window !== 'undefined') window.__etStAppReadyEmitted = true;
    const ctx = window.SillyTavern?.getContext?.();
    await ctx?.eventSource?.emit?.('APP_READY');
}

async function prepareHost() {
    const implUrl = `${window.location.origin}/et-st/impl.js`;
    const impl = await import(/* @vite-ignore */ implUrl);
    if (typeof impl.ensureStDom === 'function') await impl.ensureStDom();
    if (typeof impl.refreshFacadeContext === 'function') await impl.refreshFacadeContext();
    ensureMountSlots();
}

export function activateStExtension(entry) {
    if (!ST_EXTENSION_HOST_ENABLED) return Promise.resolve({ ok: false, skipped: true });
    if (!entry || entry.enabled === false) return Promise.resolve({ ok: false, skipped: true });
    const key = String(entry.name || entry.script || entry.legacy_script || '');
    if (!key) return Promise.resolve({ ok: false, error: 'No script URL' });
    if (importedNames.has(key)) return Promise.resolve({ ok: true, skipped: true });
    importedNames.add(key);
    return (async () => {
        await prepareHost();
        return activateLoaded(entry, key);
    })();
}

function activateLoaded(entry, key) {
    if (entry.css) {
        const existing = document.querySelector(`link[data-st-ext-css="${entry.name}"]`);
        if (!existing) {
            const link = document.createElement('link');
            link.rel = 'stylesheet';
            link.href = entry.css;
            link.dataset.stExtCss = entry.name || 'ext';
            document.head.appendChild(link);
        }
    }
    if (entry.generate_interceptor && window.SillyTavern?.registerExtensionInterceptor) {
        window.SillyTavern.registerExtensionInterceptor(entry.generate_interceptor);
    }
    const scriptUrl = entry.script || entry.legacy_script;
    if (!scriptUrl) {
        importedNames.delete(key);
        return Promise.resolve({ ok: false, error: 'No script URL' });
    }
    const fullUrl = scriptUrl.startsWith('http') ? scriptUrl : `${window.location.origin}${scriptUrl}`;
    return (async () => {
        const before = slotSnapshots();
        try {
            const mod = await import(/* @vite-ignore */ fullUrl);
            if (typeof mod.init === 'function') await mod.init();
            foldNewNodes(before);
            settleExtensionChrome();
            return { ok: true };
        } catch (err) {
            importedNames.delete(key);
            return { ok: false, error: String(err?.message || err || 'Load failed') };
        }
    })();
}

export function autoLoadRegisteredStExtensions() {
    if (!ST_EXTENSION_HOST_ENABLED) return Promise.resolve([]);
    if (bootPromise) return bootPromise;
    bootPromise = (async () => {
        try {
            const res = await fetch('/api/extensions/st-registry');
            if (!res.ok) return [];
            const data = await res.json().catch(() => ({}));
            const list = Array.isArray(data.extensions) ? data.extensions : [];
            const ordered = [...list]
                .filter((item) => item && item.enabled !== false)
                .sort((a, b) => (Number(a.loading_order) || 100) - (Number(b.loading_order) || 100));
            clearSettingsSlots();
            const outcomes = [];
            for (const item of ordered) {
                const out = await activateStExtension(item);
                outcomes.push({ name: item.name, ...out });
            }
            await emitAppReadyOnce();
            settleExtensionChrome();
            window.setTimeout(settleExtensionChrome, 400);
            window.setTimeout(settleExtensionChrome, 1200);
            return outcomes;
        } catch {
            return [];
        }
    })();
    if (typeof window !== 'undefined') window.__etStExtBoot = bootPromise;
    return bootPromise;
}

export async function adoptAndActivate(paths) {
    if (!ST_EXTENSION_HOST_ENABLED) return { ok: true, extensions: [], skipped: [], outcomes: [] };
    const list = (Array.isArray(paths) ? paths : []).map((p) => String(p || '').trim()).filter(Boolean);
    if (!list.length) return { ok: true, extensions: [], skipped: [], outcomes: [] };
    const res = await fetch('/api/extensions/st-adopt', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ paths: list }),
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) {
        return {
            ok: false,
            error: typeof data.detail === 'string' ? data.detail : 'Could not load those extensions',
            extensions: [],
            skipped: [],
            outcomes: [],
        };
    }
    const outcomes = [];
    for (const entry of data.extensions || []) {
        const out = await activateStExtension(entry);
        outcomes.push({ name: entry.display_name || entry.name, ...out });
    }
    return {
        ok: true,
        extensions: data.extensions || [],
        skipped: Array.isArray(data.skipped) ? data.skipped : [],
        outcomes,
    };
}

export default function StExtensionTry({
    discovered = null,
    busy = false,
    onSelectionChange = null,
    variant = 'full',
}) {
    const [selected, setSelected] = useState({});
    const [gitUrl, setGitUrl] = useState('');
    const [error, setError] = useState('');
    const [note, setNote] = useState('');
    const [registry, setRegistry] = useState([]);
    const [working, setWorking] = useState(false);

    async function refreshRegistry() {
        const res = await fetch('/api/extensions/st-registry').catch(() => null);
        if (!res || !res.ok) return;
        const data = await res.json().catch(() => ({}));
        if (Array.isArray(data.extensions)) setRegistry(data.extensions);
    }

    useEffect(() => {
        if (!ST_EXTENSION_HOST_ENABLED) return;
        if (variant === 'scan') return;
        void refreshRegistry();
    }, [variant]);

    useEffect(() => {
        const next = {};
        for (const item of discovered || []) {
            if (item?.runnable) next[item.path] = true;
        }
        setSelected(next);
    }, [discovered]);

    useEffect(() => {
        if (typeof onSelectionChange !== 'function') return;
        const paths = Object.entries(selected).filter(([, on]) => on).map(([path]) => path);
        onSelectionChange(paths);
    }, [selected, onSelectionChange]);

    async function loadSelected() {
        const paths = Object.entries(selected).filter(([, on]) => on).map(([path]) => path);
        if (!paths.length) return;
        setWorking(true);
        setError('');
        setNote('');
        const out = await adoptAndActivate(paths);
        setWorking(false);
        if (!out.ok) {
            setError(out.error || 'Could not load those extensions');
            return;
        }
        const failed = (out.outcomes || []).filter((row) => row && row.ok === false && !row.skipped);
        const loaded = (out.outcomes || []).filter((row) => row?.ok).map((row) => row.name);
        const skipped = (out.skipped || []).length;
        const parts = [];
        if (loaded.length) parts.push(`Loaded ${loaded.join(', ')}`);
        if (failed.length) parts.push(`${failed.length} failed to start`);
        if (skipped) parts.push(`${skipped} skipped`);
        setNote(parts.join('. ') || 'Nothing new to load');
        if (failed.length) setError(failed.map((row) => `${row.name}: ${row.error}`).join(' '));
        await refreshRegistry();
    }

    async function loadGit() {
        const url = gitUrl.trim();
        if (!url) return;
        setWorking(true);
        setError('');
        setNote('');
        const response = await fetch('/api/extensions/st-install', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ url }),
        });
        const data = await response.json().catch(() => ({}));
        if (!response.ok) {
            setWorking(false);
            setError(typeof data.detail === 'string' ? data.detail : 'Could not install that link');
            return;
        }
        const out = await activateStExtension(data);
        setWorking(false);
        if (!out.ok) {
            setError(out.error || 'Installed, but it did not start');
            return;
        }
        setNote(data.display_name || data.name || 'Loaded');
        await refreshRegistry();
    }

    async function toggleExt(item, enabled) {
        const name = item?.name;
        if (!name) return;
        const res = await fetch('/api/extensions/st-toggle', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ name, enabled }),
        });
        const data = await res.json().catch(() => ({}));
        if (Array.isArray(data.extensions)) setRegistry(data.extensions);
        if (!enabled) return;
        const live = (data.extensions || []).find((row) => row.name === name) || item;
        const out = await activateStExtension(live);
        if (!out.ok && !out.skipped) setError(`${item.display_name || name}: ${out.error || 'Did not start'}`);
    }

    if (!ST_EXTENSION_HOST_ENABLED) return null;

    const found = Array.isArray(discovered) ? discovered : null;
    const runnableCount = (found || []).filter((item) => item.runnable).length;
    const showGit = variant !== 'scan';

    if (!showGit && !(found && found.length) && !error && !note) return null;

    return (
        <div className={`et-studio-import-preview et-st-ext-host${showGit ? '' : ' et-st-ext-host--scan'}`}>
            {found && found.length > 0 ? (
                <>
                    <p className="et-studio-import-lbl">Extensions</p>
                    <div className="et-st-ext-grid" role="group" aria-label="Extensions in this folder">
                        {found.map((item) => (
                            <label key={item.path || item.name} className="et-st-ext-card">
                                <input
                                    type="checkbox"
                                    disabled={!item.runnable || busy || working}
                                    checked={Boolean(item.runnable && selected[item.path])}
                                    onChange={(e) => setSelected((prev) => ({ ...prev, [item.path]: e.target.checked }))}
                                />
                                <span className="et-st-ext-card__name">
                                    {item.display_name || item.name}
                                    {whereUsed(item) ? <span className="et-st-ext-card__where">{whereUsed(item)}</span> : null}
                                </span>
                            </label>
                        ))}
                    </div>
                    {showGit ? (
                        <GhostButton type="button" disabled={busy || working || runnableCount === 0} onClick={loadSelected}>
                            {working ? 'Loading…' : 'Load extensions'}
                        </GhostButton>
                    ) : null}
                </>
            ) : null}
            {showGit ? (
                <>
                    <label className="et-studio-import-lbl" htmlFor="et-st-ext-git">
                        GitHub
                    </label>
                    <div className="et-st-ext-add-row">
                        <input
                            id="et-st-ext-git"
                            className="et-studio-input"
                            value={gitUrl}
                            placeholder="https://github.com/…"
                            onChange={(event) => setGitUrl(event.target.value)}
                        />
                        <GhostButton type="button" disabled={busy || working || !gitUrl.trim()} onClick={loadGit}>
                            Install
                        </GhostButton>
                    </div>
                </>
            ) : null}
            {error ? <p className="et-studio-import-err">{error}</p> : null}
            {note ? <p className="et-st-ext-ok">{note}</p> : null}
            {showGit && registry.length > 0 ? (
                <div className="et-st-ext-saved">
                    <p className="et-studio-import-lbl">Saved</p>
                    <div className="et-st-ext-grid" role="group" aria-label="Saved extensions">
                        {registry.map((item) => {
                            const on = item.enabled !== false;
                            return (
                                <label key={item.name} className={`et-st-ext-card${on ? '' : ' is-off'}`}>
                                    <input
                                        type="checkbox"
                                        checked={on}
                                        onChange={(e) => toggleExt(item, e.target.checked)}
                                    />
                                    <span className="et-st-ext-card__name">
                                    {item.display_name || item.name}
                                    {whereUsed(item) ? <span className="et-st-ext-card__where">{whereUsed(item)}</span> : null}
                                </span>
                                </label>
                            );
                        })}
                    </div>
                </div>
            ) : null}
        </div>
    );
}
