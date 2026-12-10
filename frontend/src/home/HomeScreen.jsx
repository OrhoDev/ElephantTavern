import { memo, useCallback, useEffect, useMemo, useRef, useState } from 'react';
import './home.css';
import { useNotifications } from '../context/NotificationContext';
import HomeShelfRail from './HomeShelfRail';
import HomeSessionCardShell from './HomeSessionCardMenu';
import DeploymentPanel from './DeploymentPanel';
import CustomSelect from '../components/ui/CustomSelect';
import GhostButton from '../components/ui/GhostButton';
import HomeCardButton from '../components/ui/HomeCardButton';
import CharacterBrowseModal from './CharacterBrowseModal';
import RecentChatsModal from './RecentChatsModal';
import WorldsBrowseModal from './WorldsBrowseModal';
import ModalCloseButton from '../components/ui/ModalCloseButton';
import CharacterImportModal from '../studio/components/CharacterImportModal';
import { useNarrowLayout } from '../hooks/useNarrowLayout';
import { joinList } from '../utils/inlineText';
import { resolvePortraitUrl } from '../utils/portraitUrl';
import { deployPlayerLabel, loadDeployPrefs } from '../utils/deployPrefs';
import { buildQuickTalkOverrides } from '../utils/playLaunch';
import { persistTalkLaunch } from '../utils/talkPrefs';
import { promptAndScanImportedChats } from '../utils/importMemoryScan';
import EtInlineSpinner from '../components/ui/EtInlineSpinner';
import { initialsFromLabel } from '../utils/initials';
import { deleteStudioCharacter } from '../studio/utils/characterRecords';

function viewAllLabel(total, previewCount) {
    const n = Number(total) || 0;
    const shown = Number(previewCount) || 0;
    return n > shown ? `View all (${n})` : 'View all';
}

const LS_MRU_WORLDS = 'et_home_mru_worlds';
/** Horizontal shelf preview; full list opens in All chats. */
const RECENT_CHATS_SHELF = 12;
const SHELF_NARROW_PREVIEW = 5;

function previewShelf(items, { narrow, expanded }) {
    if (!narrow || expanded || !Array.isArray(items)) return items || [];
    return items.slice(0, SHELF_NARROW_PREVIEW);
}

function ShelfMoreButton({ items, expanded, narrow, onToggle }) {
    const hidden = narrow ? Math.max(0, (items?.length || 0) - SHELF_NARROW_PREVIEW) : 0;
    if (hidden <= 0) return null;
    return (
        <GhostButton
            type="button"
            className="et-home-shelf__more"
            aria-expanded={expanded}
            onClick={onToggle}
        >
            {expanded ? 'Show less' : `Show ${hidden} more`}
        </GhostButton>
    );
}

function readMru(key) {
    try {
        const raw = JSON.parse(localStorage.getItem(key) || '[]');
        return Array.isArray(raw) ? raw : [];
    } catch {
        return [];
    }
}

function bumpMru(key, id) {
    if (!id) return;
    try {
        const prev = readMru(key).filter((x) => x !== id);
        prev.unshift(id);
        localStorage.setItem(key, JSON.stringify(prev.slice(0, 80)));
    } catch {
        /* ignore */
    }
}

function sortWorldsByMru(worlds, order) {
    const pos = (id) => {
        const i = order.indexOf(id);
        return i === -1 ? 10000 : i;
    };
    return [...(worlds || [])].sort((a, b) => pos(a.id) - pos(b.id));
}

function sortPersonasAlpha(personas) {
    return [...(personas || [])].sort((a, b) => {
        const an = String(a?.name || a?.char_key || '').trim();
        const bn = String(b?.name || b?.char_key || '').trim();
        return an.localeCompare(bn, undefined, { sensitivity: 'base' });
    });
}

function catalogPersonaImageUrl(persona, apiBase) {
    if (!persona || typeof persona !== 'object') return '';
    return resolvePortraitUrl(persona.portrait, apiBase, persona.world_id || '');
}

function displayWorldSlug(raw) {
    const s = String(raw ?? '').trim();
    if (!s) return 'standalone';
    if (s.includes('StateManager') && s.includes('object at')) return 'standalone';
    if (s.startsWith('<') && s.includes(' object at 0x')) return 'standalone';
    if (s.toLowerCase().startsWith('dm_')) return 'character DM';
    return s;
}

function worldCoverUrl(coverImage, apiBase) {
    if (!coverImage) return '';
    if (coverImage.startsWith('http') || coverImage.startsWith('data:')) {
        return coverImage;
    }
    const base = apiBase.replace(/\/$/, '');
    return `${base}${coverImage.startsWith('/') ? '' : '/'}${coverImage}`;
}

function findCatalogPersona(personas, { worldId = '', charKey = '', name = '' } = {}) {
    const w = String(worldId || '').toLowerCase();
    const k = String(charKey || '').trim().toLowerCase();
    const n = String(name || '').trim().toLowerCase();
    return (
        (personas || []).find((p) => {
            const pw = String(p.world_id || '').toLowerCase();
            const pk = String(p.char_key || '').toLowerCase();
            const pn = String(p.name || '').toLowerCase();
            if (w && pw !== w) return false;
            if (k && pk === k) return true;
            if (n && (pn === n || pk === n)) return true;
            return false;
        }) || null
    );
}

function isCharacterDmSession(chat) {
    if (String(chat?.chat_mode || '').toLowerCase() === 'character_dm') return true;
    const w = String(chat?.world || '').toLowerCase();
    if (w.startsWith('dm_')) return true;
    if (String(chat?.sandbox_world_id || '').toLowerCase().startsWith('dm_')) return true;
    const title = String(chat?.title || '');
    return w === 'standalone' && title && !title.includes(':');
}

/** Character DM cards: RP name on top, character name below. */
function characterDmCardTitles(chat) {
    const charName = String(chat?.target_character_name || '').trim();
    const raw = String(chat?.title || '').trim();
    if (!raw) {
        return { rpName: charName || 'Character DM', charName };
    }
    if (charName && raw.endsWith(` - ${charName}`)) {
        return { rpName: raw.slice(0, -(charName.length + 3)).trim() || charName, charName };
    }
    const sep = ' - ';
    const idx = raw.lastIndexOf(sep);
    if (idx > 0) {
        return {
            rpName: raw.slice(0, idx).trim(),
            charName: raw.slice(idx + sep.length).trim() || charName,
        };
    }
    return { rpName: raw, charName };
}

function formatSessionUpdatedAt(raw) {
    const s = String(raw || '').trim();
    if (!s) return '';
    const then = new Date(s);
    if (Number.isNaN(then.getTime())) return '';
    const now = Date.now();
    const diffMs = Math.max(0, now - then.getTime());
    const mins = Math.floor(diffMs / 60000);
    if (mins < 1) return 'Just now';
    if (mins < 60) return `${mins}m ago`;
    const hours = Math.floor(mins / 60);
    if (hours < 24) return `${hours}h ago`;
    const days = Math.floor(hours / 24);
    if (days === 1) return 'Yesterday';
    if (days < 7) return `${days}d ago`;
    try {
        return then.toLocaleDateString(undefined, { month: 'short', day: 'numeric' });
    } catch {
        return '';
    }
}

function sessionCardPersona(chat) {
    return String(chat?.user_character_label || chat?.user_character || '').trim();
}

/** Shelf meta: one identity signal + when. Keep it short for phone cards. */
function sessionCardMetaParts(chat, { includeTarget = false } = {}) {
    const parts = [];
    if (includeTarget) {
        const target = String(chat?.target_character_name || '').trim();
        if (target) parts.push(target);
    } else {
        const scene = String(chat?.scene || '').trim();
        const persona = sessionCardPersona(chat);
        if (scene && scene.toLowerCase() !== 'open scene') {
            parts.push(scene);
        } else if (persona) {
            parts.push(persona);
        }
    }
    const when = formatSessionUpdatedAt(chat?.updated_at);
    if (when) parts.push(when);
    if (chat?.demo) parts.push('Demo');
    return parts;
}

function renderSessionCardInfo(chat) {
    if (isCharacterDmSession(chat)) {
        const { rpName, charName } = characterDmCardTitles(chat);
        const meta = sessionCardMetaParts(
            { ...chat, target_character_name: charName || chat?.target_character_name },
            { includeTarget: true },
        ).join(', ');
        return (
            <div className="et-home-card__info">
                <span className="et-home-card__title">{rpName}</span>
                {meta ? <span className="et-home-card__meta">{meta}</span> : null}
            </div>
        );
    }
    const meta = sessionCardMetaParts(chat).join(', ');
    return (
        <div className="et-home-card__info">
            <span className="et-home-card__title">{chat.title}</span>
            {meta ? <span className="et-home-card__meta">{meta}</span> : null}
        </div>
    );
}

function worldCardCharacterLabel(count) {
    const n = Number(count) || 0;
    return n === 1 ? '1 character' : `${n} characters`;
}

function sessionCardMonogram(chat) {
    if (isCharacterDmSession(chat)) {
        const { rpName, charName } = characterDmCardTitles(chat);
        return initialsFromLabel(charName || rpName || chat?.title);
    }
    return initialsFromLabel(
        chat?.user_character_label || chat?.user_character || chat?.title,
    );
}

function resolveSessionCardPortrait(chat, catalog, apiBase) {
    const personas = catalog?.personas || [];
    const worlds = catalog?.worlds || [];

    if (isCharacterDmSession(chat)) {
        const sourceWorld = String(
            chat.source_world_id || chat.target_world_id || chat.world || '',
        ).toLowerCase();
        const targetKey = String(chat.target_character_id || '').trim().toLowerCase();
        let match =
            (targetKey && findCatalogPersona(personas, { worldId: sourceWorld, charKey: targetKey }))
            || (targetKey && findCatalogPersona(personas, { charKey: targetKey }))
            || findCatalogPersona(personas, { name: chat.title });
        if (match) return catalogPersonaImageUrl(match, apiBase);
        return '';
    }

    const worldSlug = String(chat.world || '').toLowerCase();
    const pc = String(chat.user_character || '').trim();
    const match =
        findCatalogPersona(personas, { worldId: worldSlug, charKey: pc })
        || findCatalogPersona(personas, { worldId: worldSlug, name: pc });
    if (match) return catalogPersonaImageUrl(match, apiBase);

    const worldEntry = worlds.find((w) => String(w.id || '').toLowerCase() === worldSlug);
    if (worldEntry?.cover_image) return worldCoverUrl(worldEntry.cover_image, apiBase);
    return '';
}

function isUserWorld(world) {
    return String(world?.id || '').trim() !== 'standalone';
}

function personaShelfWorldLabel(worldId, worlds) {
    const id = String(worldId || '').trim();
    if (!id || id === 'standalone') return 'Library';
    const match = (worlds || []).find((w) => String(w.id || '').trim() === id);
    return String(match?.display_name || id).trim() || id;
}

function personaCardSubtitle(persona, worlds) {
    const linked = Array.isArray(persona?.linked_worlds)
        ? persona.linked_worlds.map((w) => String(w || '').trim()).filter(Boolean)
        : [];
    if (linked.length === 1) {
        return personaShelfWorldLabel(linked[0], worlds);
    }
    if (linked.length > 1) {
        return linked.map((w) => personaShelfWorldLabel(w, worlds)).join(', ');
    }
    const wid = String(persona?.world_id || '').trim();
    if (!wid || wid === 'standalone') return 'Library';
    return personaShelfWorldLabel(wid, worlds);
}

function EmptyGhostCard({ variant, icon, label, hint, onClick, disabled = false, title }) {
    return (
        <HomeCardButton
            type="button"
            className={`et-home-card et-home-card--empty et-home-card--${variant}${disabled ? ' et-home-card--empty-disabled' : ''}`}
            onClick={disabled ? undefined : onClick}
            disabled={disabled}
            title={title}
        >
            <span className="et-home-card__empty-icon" aria-hidden>
                {icon}
            </span>
            <span className="et-home-card__empty-label">{label}</span>
            {hint ? <span className="et-home-card__empty-sub">{hint}</span> : null}
        </HomeCardButton>
    );
}

function HomeScreen({
    apiBase,
    savedSessions,
    sessionsLoaded = false,
    loadSession,
    launchFromHome,
    setWorldName: _setWorldName,
    setRosterNonce: _setRosterNonce,
    isDemoMode,
    initError = '',
    onDismissInitError = () => {},
    loading,
    deleteSession = async () => {},
    exportSession = async () => {},
    renameSession = async () => false,
    onStudioOpenWorld,
    onStudioOpenCharacter,
    onStudioOpenPersonaInstance,
    onStudioOpenSection: _onStudioOpenSection,
    onStudioForgeWorld,
    onStudioForgeCharacter,
    onStudioForgePersona,
    onStudioImportCharacter: _onStudioImportCharacter,
    refetchSessions,
    initialCatalog,
    initialHydrated,
    onCatalogLoaded,
    pendingWorldDeployId = null,
    onPendingWorldDeployHandled,
    pendingImportTab = null,
    onPendingImportHandled,
    talkAfterCardImport = false,
    onTalkAfterCardImportHandled,
    hasAnyBackend = true,
    onNeedBackend,
}) {
    const { notify, confirm: modalConfirm, prompt: modalPrompt } = useNotifications();
    const narrow = useNarrowLayout();
    const [catalog, setCatalog] = useState(
        initialCatalog || { worlds: [], personas: [], library_personas: [], resume: null },
    );
    const [catalogError, setCatalogError] = useState('');
    const [catalogHydrated, setCatalogHydrated] = useState(initialHydrated || false);
    const [deploy, setDeploy] = useState(null);
    const [charSetupWorld, setCharSetupWorld] = useState(null);
    const [browseOpen, setBrowseOpen] = useState(false);
    const [browseWorldId, setBrowseWorldId] = useState('');
    const [browseWorldLabel, setBrowseWorldLabel] = useState('');
    const [chatsBrowseOpen, setChatsBrowseOpen] = useState(false);
    const [worldsBrowseOpen, setWorldsBrowseOpen] = useState(false);
    const [expandedShelves, setExpandedShelves] = useState({});
    const toggleShelf = (key) => {
        setExpandedShelves((prev) => ({ ...prev, [key]: !prev[key] }));
    };
    const [activePersonaWorld, setActivePersonaWorld] = useState('all');
    const [catalogRefreshing, setCatalogRefreshing] = useState(false);
    const [importOpen, setImportOpen] = useState(false);
    const [importTab, setImportTab] = useState('card');
    const [importFile, setImportFile] = useState(null);
    const [homeDragOver, setHomeDragOver] = useState(false);
    const [launchingKey, setLaunchingKey] = useState(null);
    const dragDepthRef = useRef(0);

    const launchBusy = Boolean(loading || launchingKey);

    const ensureBackend = () => {
        if (hasAnyBackend) return true;
        onNeedBackend?.();
        return false;
    };

    const gatedLoadSession = (sid) => {
        if (!ensureBackend()) return;
        return loadSession(sid);
    };

    useEffect(() => {
        if (!loading) setLaunchingKey(null);
    }, [loading]);

    const onCatalogLoadedRef = useRef(onCatalogLoaded);
    onCatalogLoadedRef.current = onCatalogLoaded;

    const fetchCatalog = useCallback(async () => {
        setCatalogError('');
        try {
            const r = await fetch(`${apiBase}/api/home/catalog`, { signal: AbortSignal.timeout(15000) });
            if (!r.ok) {
                const t = await r.text();
                throw new Error(t || `HTTP ${r.status}`);
            }
            const d = await r.json();
            const newCat = {
                worlds: Array.isArray(d.worlds) ? d.worlds : [],
                personas: Array.isArray(d.personas) ? d.personas : [],
                library_personas: Array.isArray(d.library_personas) ? d.library_personas : [],
                resume: d.resume || null,
            };
            setCatalog(newCat);
            onCatalogLoadedRef.current?.(newCat);
            return newCat;
        } catch {
            setCatalogError("Couldn’t load the library catalog. Is the API running?");
            return false;
        } finally {
            setCatalogHydrated(true);
        }
    }, [apiBase]);

    const refreshLibrary = useCallback(async () => {
        setCatalogRefreshing(true);
        const ok = await fetchCatalog();
        if (ok) notify('Library refreshed', 'success', 3500);
        else notify("Couldn't refresh the library.", 'error');
        setCatalogRefreshing(false);
    }, [fetchCatalog, notify]);

    useEffect(() => {
        if (initialHydrated) {
            setCatalogHydrated(true);
            return;
        }
        fetchCatalog();
    }, [apiBase, initialHydrated, fetchCatalog]);

    useEffect(() => {
        if (!initialHydrated || !initialCatalog) return;
        setCatalog(initialCatalog);
        setCatalogHydrated(true);
    }, [initialHydrated, initialCatalog]);

    const mruW = readMru(LS_MRU_WORLDS);

    const sortedWorlds = useMemo(
        () => sortWorldsByMru(catalog.worlds, mruW),
        [catalog.worlds, mruW],
    );
    // World character shelves stay A–Z; recent chats / worlds keep MRU.
    const sortedPersonas = useMemo(
        () => sortPersonasAlpha(catalog.personas),
        [catalog.personas],
    );
    const personaWorldFilters = useMemo(() => {
        const counts = new Map();
        for (const p of sortedPersonas) {
            const worldId = String(p?.world_id || '').trim();
            if (!worldId) continue;
            counts.set(worldId, (counts.get(worldId) || 0) + 1);
        }
        const labels = new Map(
            (catalog.worlds || []).map((w) => {
                const id = String(w.id || '').trim();
                const label = id === 'standalone' ? 'Library' : String(w.display_name || w.id || '').trim();
                return [id, label];
            }),
        );
        const orderedWorldIds = [
            ...sortedWorlds.map((w) => String(w.id || '').trim()).filter(Boolean),
            ...Array.from(counts.keys()).filter((id) => !labels.has(id)),
        ];
        return orderedWorldIds
            .filter((id, idx) => orderedWorldIds.indexOf(id) === idx)
            .map((id) => ({ id, label: labels.get(id) || id, count: counts.get(id) || 0 }))
            .filter((x) => x.count > 0)
            .sort((a, b) => {
                if (a.id === 'standalone') return 1;
                if (b.id === 'standalone') return -1;
                return 0;
            });
    }, [catalog.worlds, sortedPersonas, sortedWorlds]);
    const visiblePersonas = useMemo(() => {
        if (activePersonaWorld === 'all') return sortedPersonas;
        return sortedPersonas.filter((p) => String(p.world_id || '').trim() === activePersonaWorld);
    }, [activePersonaWorld, sortedPersonas]);

    /** Group personas for per-world rows (empty world_id → `__none`). */
    const personasByWorld = useMemo(() => {
        const map = new Map();
        for (const p of sortedPersonas) {
            const wid = String(p.world_id || '').trim();
            const key = wid || '__none';
            if (!map.has(key)) map.set(key, []);
            map.get(key).push(p);
        }
        return map;
    }, [sortedPersonas]);

    const worldFilterOptions = useMemo(
        () => [
            { value: 'all', label: `All worlds (${sortedPersonas.length})` },
            ...personaWorldFilters.map((f) => ({ value: f.id, label: `${f.label} (${f.count})` })),
        ],
        [sortedPersonas.length, personaWorldFilters],
    );

    const openWorldDeploy = (w) => {
        if (!ensureBackend()) return;
        bumpMru(LS_MRU_WORLDS, w.id);
        setDeploy({ mode: 'world', world: w });
    };

    const launchCharacterTalk = (p) => {
        if (launchBusy) return;
        if (!ensureBackend()) return;
        const key = `${p.world_id}::${p.char_key}`;
        const overrides = buildQuickTalkOverrides({ persona: p, catalog });
        if (!overrides) {
            setDeploy({ mode: 'persona', persona: p });
            return;
        }
        setLaunchingKey(key);
        persistTalkLaunch(overrides);
        void Promise.resolve(launchFromHome(overrides))
            .then((ok) => {
                if (ok === false) setLaunchingKey(null);
            })
            .catch(() => {
                setLaunchingKey(null);
            });
    };

    const renderPersonaCard = (p) => {
        const portrait = catalogPersonaImageUrl(p, apiBase);
        const key = `${p.world_id}::${p.char_key}`;
        const isLaunching = launchingKey === key;
        const initials = initialsFromLabel(p.name);
        return (
            <HomeCardButton
                key={key}
                type="button"
                className={`et-home-card et-home-card--persona${isLaunching ? ' is-launching' : ''}`}
                disabled={launchBusy}
                aria-busy={isLaunching || undefined}
                onClick={() => launchCharacterTalk(p)}
            >
                <div className="et-home-card__body">
                    {portrait ? (
                        <div className="et-home-card__img" style={{ backgroundImage: `url(${portrait})` }} />
                    ) : (
                        <div className="et-home-card__monogram">{initials}</div>
                    )}
                    {isLaunching ? (
                        <div className="et-home-card__launch" role="status">
                            <EtInlineSpinner className="et-home-card__launch-spinner" />
                            <span className="et-home-card__launch-label">Opening…</span>
                        </div>
                    ) : null}
                </div>
                <div className="et-home-card__info">
                    <span className="et-home-card__title">{p.name}</span>
                    <span className="et-home-card__sub">{personaCardSubtitle(p, catalog.worlds)}</span>
                </div>
            </HomeCardButton>
        );
    };

    const renderPersonaGroup = (id, label, list, appendImport = false) => {
        if (!list.length) return null;
        const key = `chars:${id}`;
        const expanded = Boolean(expandedShelves[key]);
        const visible = previewShelf(list, { narrow, expanded });
        return (
            <div key={id} className="et-home-personas-world">
                <div className="et-home-personas-world__head">
                    <h3 className="et-home-personas-world__title">{label}</h3>
                    <GhostButton
                        type="button"
                        className="et-home-shelf__refresh"
                        onClick={() => openCharacterBrowse(id, label)}
                        title={`Browse ${label}`}
                    >
                        {viewAllLabel(list.length, visible.length)}
                    </GhostButton>
                </div>
                <HomeShelfRail className="et-home-shelf__rail et-home-shelf__rail--tall et-home-shelf__rail--scroll">
                    <div className="et-home-shelf__strip">
                        {visible.map(renderPersonaCard)}
                        {appendImport ? emptyCharacterImport : null}
                    </div>
                </HomeShelfRail>
                <ShelfMoreButton
                    items={list}
                    expanded={expanded}
                    narrow={narrow}
                    onToggle={() => toggleShelf(key)}
                />
            </div>
        );
    };

    useEffect(() => {
        if (activePersonaWorld === 'all') return;
        if (!personaWorldFilters.some((f) => f.id === activePersonaWorld)) {
            setActivePersonaWorld('all');
        }
    }, [activePersonaWorld, personaWorldFilters]);

    useEffect(() => {
        const wid = String(pendingWorldDeployId || '').trim().toLowerCase();
        if (!wid || !catalogHydrated) return;
        const w = (catalog?.worlds || []).find((x) => String(x.id || '').toLowerCase() === wid);
        if (w) {
            openWorldDeploy(w);
            onPendingWorldDeployHandled?.();
        }
    }, [pendingWorldDeployId, catalogHydrated, catalog?.worlds, onPendingWorldDeployHandled]);

    const openImportModal = useCallback((tab = 'card', file = null) => {
        setImportTab(tab);
        setImportFile(file);
        setImportOpen(true);
    }, []);

    useEffect(() => {
        const tab = String(pendingImportTab || '').trim();
        if (!tab || !catalogHydrated) return;
        openImportModal(tab);
        onPendingImportHandled?.();
    }, [pendingImportTab, catalogHydrated, openImportModal, onPendingImportHandled]);

    const openCharacterBrowse = (worldId = '', worldLabel = '') => {
        if (!sortedPersonas.length) {
            openImportModal('card');
            return;
        }
        setBrowseWorldId(worldId);
        setBrowseWorldLabel(worldLabel);
        setBrowseOpen(true);
    };

    const handleBrowseCharacters = () => {
        if (activePersonaWorld && activePersonaWorld !== 'all') {
            const label = personaWorldFilters.find((f) => f.id === activePersonaWorld)?.label || '';
            openCharacterBrowse(activePersonaWorld, label);
            return;
        }
        openCharacterBrowse();
    };

    const afterCardImported = async (info) => {
        const launchNow = Boolean(talkAfterCardImport);
        onTalkAfterCardImportHandled?.();
        const fetchedCatalog = await fetchCatalog();
        const name = info?.name ? String(info.name) : 'Character';
        const persona = {
            world_id: info?.worldId || 'standalone',
            char_key: info?.charId,
            name,
        };
        const overrides = launchNow && info?.charId
            ? buildQuickTalkOverrides({
                persona,
                catalog: fetchedCatalog && typeof fetchedCatalog === 'object' ? fetchedCatalog : catalog,
            })
            : null;
        if (overrides) {
            notify(`${name} is ready.`, 'success');
            persistTalkLaunch(overrides);
            void Promise.resolve(launchFromHome(overrides));
            return;
        }
        notify(
            info?.reviewRequired
                ? `${name} added to the library. Open Studio if you want to fill empty ElephantTavern fields.`
                : `${name} added to the library. Talk from Home.`,
            'success',
        );
    };

    const afterChatImported = async (data) => {
        await Promise.all([fetchCatalog(), refetchSessions?.()]);
        const sessions = Array.isArray(data?.sessions) ? data.sessions : [];
        const n = sessions.length;
        const stub = sessions.some((s) => s?.stub) || data?.stub_recommended;
        notify(
            n === 1
                ? `Imported chat with ${sessions[0]?.char_name || 'character'}.`
                : `Imported ${n} chats.`,
            'success',
        );
        if (stub) {
            notify(
                'Some chat exports only include names. Drop a character PNG/JSON if you have the card.',
                'info',
            );
        }
        (data?.warnings || []).slice(0, 3).forEach((w) => notify(String(w), 'info'));
        void promptAndScanImportedChats(apiBase, sessions, { confirm: modalConfirm, notify });
    };

    const onHomeDragEnter = (e) => {
        if (!e.dataTransfer?.types?.includes('Files')) return;
        e.preventDefault();
        dragDepthRef.current += 1;
        setHomeDragOver(true);
    };

    const onHomeDragLeave = (e) => {
        if (!e.dataTransfer?.types?.includes('Files')) return;
        e.preventDefault();
        dragDepthRef.current = Math.max(0, dragDepthRef.current - 1);
        if (dragDepthRef.current === 0) setHomeDragOver(false);
    };

    const onHomeDragOver = (e) => {
        if (!e.dataTransfer?.types?.includes('Files')) return;
        e.preventDefault();
        e.dataTransfer.dropEffect = 'copy';
    };

    const onHomeDrop = (e) => {
        e.preventDefault();
        dragDepthRef.current = 0;
        setHomeDragOver(false);
        const f = e.dataTransfer?.files?.[0];
        if (!f) return;
        void (async () => {
            const n = String(f.name || '').toLowerCase();
            if (n.endsWith('.zip') || n.endsWith('.byaf')) {
                openImportModal('chat', f);
                return;
            }
            if (n.endsWith('.jsonl') || n.endsWith('.txt') || n.endsWith('.md')) {
                openImportModal('chat', f);
                return;
            }
            if (n.endsWith('.png')) {
                openImportModal('card', f);
                return;
            }
            let head = '';
            try {
                head = await f.slice(0, 500).text();
            } catch {
                head = '';
            }
            if (head.includes('ElephantTavern') || (head.includes('"turn_log"') && head.includes('"metadata"'))) {
                const fd = new FormData();
                fd.append('file', f);
                try {
                    const r = await fetch(`${apiBase.replace(/\/$/, '')}/api/import/ingest`, { method: 'POST', body: fd });
                    const data = await r.json().catch(() => ({}));
                    if (!r.ok) {
                        notify(typeof data.detail === 'string' ? data.detail : 'Could not import that file.', 'error');
                        return;
                    }
                    if (data.kind === 'session' || data.session_id) {
                        await Promise.all([fetchCatalog(), refetchSessions?.()]);
                        notify('Imported ElephantTavern session.', 'success');
                        return;
                    }
                    if (data.kind === 'chat' || data.sessions) {
                        await afterChatImported(data);
                        return;
                    }
                    await afterCardImported(data);
                } catch (err) {
                    notify(String(err), 'error');
                }
                return;
            }
            if (
                head.includes('"histories"')
                || head.includes('"mes"')
                || head.includes('is_user')
                || head.includes('"messages"')
                || head.includes('"ChatItems"')
                || head.includes('"chatItems"')
                || head.includes('is_bot')
                || head.includes('"mapping"')
                || head.includes('"conversations"')
            ) {
                const fd = new FormData();
                fd.append('file', f);
                try {
                    const r = await fetch(`${apiBase.replace(/\/$/, '')}/api/import/ingest`, { method: 'POST', body: fd });
                    const data = await r.json().catch(() => ({}));
                    if (!r.ok) {
                        notify(typeof data.detail === 'string' ? data.detail : 'Could not import that file.', 'error');
                        return;
                    }
                    const warn = Array.isArray(data.warnings) ? data.warnings.filter(Boolean) : [];
                    if (data.kind === 'session' || data.session_id) {
                        await Promise.all([fetchCatalog(), refetchSessions?.()]);
                        notify(warn.length ? warn[0] : 'Imported ElephantTavern session.', warn.length ? 'info' : 'success');
                        return;
                    }
                    if (data.kind === 'chat' || data.sessions) {
                        if (warn.length) notify(warn[0], 'info');
                        await afterChatImported(data);
                        return;
                    }
                    await afterCardImported(data);
                } catch (err) {
                    notify(String(err), 'error');
                }
                return;
            }
            openImportModal('card', f);
        })();
    };

    const handleBrowsePick = (p) => {
        setBrowseOpen(false);
        setBrowseWorldId('');
        setBrowseWorldLabel('');
        launchCharacterTalk(p);
    };

    const onEditWorldInStudio = (worldId) => {
        onStudioOpenWorld?.(worldId);
    };

    const onEditPersonaInStudio = (persona) => {
        const charKey = String(persona?.char_key || '').trim();
        if (!charKey) return;
        const worldId = String(persona?.world_id || '').trim() || 'standalone';
        onStudioOpenCharacter?.(worldId, charKey);
    };

    const confirmDeletePersona = useCallback(
        (persona) => {
            void (async () => {
                const charKey = String(persona?.char_key || persona?.char_id || '').trim();
                if (!charKey) return;
                const scopeWorld = String(persona?.world_id || '').trim() || 'standalone';
                const label = String(persona?.name || charKey).trim() || charKey;
                try {
                    const result = await deleteStudioCharacter({
                        apiBase,
                        worldId: scopeWorld,
                        charKey,
                        label,
                        confirm: modalConfirm,
                    });
                    if (result.cancelled) return;
                    if (!result.ok) {
                        notify(result.error, 'error');
                        return;
                    }
                    notify(result.isLibrary ? 'Character deleted' : 'Removed from world', 'success');
                    await fetchCatalog();
                } catch (e) {
                    notify(String(e?.message || e || 'Delete failed'), 'error');
                }
            })();
        },
        [apiBase, fetchCatalog, modalConfirm, notify],
    );

    const resumeSnapshot = catalog.resume;
    const resumePortrait = useMemo(() => {
        if (!resumeSnapshot) return '';
        return resolveSessionCardPortrait(
            {
                title: resumeSnapshot.title,
                world: resumeSnapshot.world,
                user_character: resumeSnapshot.user_character,
                chat_mode: resumeSnapshot.chat_mode,
                target_character_id: resumeSnapshot.target_character_id,
                target_world_id: resumeSnapshot.target_world_id,
                sandbox_world_id: resumeSnapshot.sandbox_world_id,
                source_world_id: resumeSnapshot.source_world_id,
            },
            catalog,
            apiBase,
        );
    }, [resumeSnapshot, catalog, apiBase]);

    const onResumeDeck = () => {
        if (!resumeSnapshot?.session_id) return;
        gatedLoadSession(resumeSnapshot.session_id);
    };

    const openRenameSession = useCallback(
        (sid, currentTitle) => {
            void (async () => {
                const next = await modalPrompt({
                    title: 'Rename Session',
                    message: 'Enter a new label for this session:',
                    defaultValue: currentTitle || sid
                });
                if (next === null) return;
                const ok = await renameSession(sid, next);
                if (ok) {
                    notify('Session renamed successfully', 'success');
                    await fetchCatalog();
                } else {
                    notify("Couldn't rename that session.", 'error');
                }
            })();
        },
        [renameSession, fetchCatalog, modalPrompt, notify],
    );

    const confirmDeleteSession = useCallback(
        (sid) => {
            void (async () => {
                const ok = await modalConfirm({
                    title: 'Delete session?',
                    message: 'Delete this save?',
                    confirmText: 'Delete',
                    type: 'danger'
                });
                if (!ok) return;
                const deleted = await deleteSession(sid);
                if (deleted) notify('Session deleted.', 'info');
                else notify('Could not delete session.', 'error');
                await fetchCatalog();
            })();
        },
        [deleteSession, fetchCatalog, modalConfirm, notify],
    );

    const runExportSession = useCallback(
        (sid) => {
            void exportSession(sid);
        },
        [exportSession],
    );
    const allChats = useMemo(() => {
        const rows = Array.isArray(savedSessions) ? savedSessions : [];
        const seen = new Set();
        const out = [];
        for (const s of rows) {
            const sid = String(s?.session_id || '').trim();
            if (!sid || seen.has(sid)) continue;
            seen.add(sid);
            out.push({
                session_id: sid,
                title: String(s?.label || s?.scene || sid),
                world: String(s?.world || ''),
                scene: String(s?.scene || '').trim(),
                user_character: String(s?.user_character || ''),
                user_character_label: String(s?.user_character_label || '').trim(),
                chat_mode: String(s?.chat_mode || ''),
                target_character_id: String(s?.target_character_id || ''),
                target_character_name: String(s?.target_character_name || ''),
                target_world_id: String(s?.target_world_id || ''),
                sandbox_world_id: String(s?.sandbox_world_id || ''),
                source_world_id: String(s?.source_world_id || ''),
                turn_count: s?.turn_log_count ?? s?.turn_count ?? 0,
                is_branch: Boolean(s?.is_branch),
                branch_point_turn: s?.branch_point_turn ?? null,
                demo: Boolean(s?.demo) || sid === 'demo_ashfall_crossing',
                updated_at: s?.updated_at || s?.created_at || '',
            });
        }
        return out;
    }, [savedSessions]);

    const recentChats = useMemo(
        () => allChats.slice(0, RECENT_CHATS_SHELF),
        [allChats],
    );

    // Catalog used to take ~2s (O(n²) world-link scans). With that fixed, only wait
    // for catalog + sessions so Recent chats do not pop in after Characters.
    const homeReady = catalogHydrated && sessionsLoaded;

    const visibleRecentChats = useMemo(() => {
        if (!narrow) return recentChats;
        return recentChats.slice(0, SHELF_NARROW_PREVIEW);
    }, [narrow, recentChats]);

    const userWorlds = useMemo(
        () => sortedWorlds.filter(isUserWorld),
        [sortedWorlds],
    );
    const visibleWorlds = previewShelf(userWorlds, {
        narrow,
        expanded: Boolean(expandedShelves.worlds),
    });

    const emptyWorldNew = (
        <EmptyGhostCard
            variant="world"
            icon="+"
            label="New world"
            onClick={() => onStudioForgeWorld?.()}
        />
    );

    const emptyWorldImport = (
        <EmptyGhostCard
            variant="world"
            icon="↗"
            label="Import world"
            onClick={() => onStudioForgeWorld?.()}
        />
    );

    const emptyWorldAdd = (
        <EmptyGhostCard
            variant="world"
            icon="+"
            label="New world"
            onClick={() => onStudioForgeWorld?.()}
        />
    );

    const emptyCharacterCreate = (
        <EmptyGhostCard
            variant="persona"
            icon="+"
            label="Create"
            onClick={() => onStudioForgeCharacter?.()}
        />
    );

    const emptyCharacterImport = (
        <EmptyGhostCard
            variant="persona"
            icon="↗"
            label="Import"
            hint="ST, C.ai, Janitor, Chub, Backyard"
            title="Card or chat"
            onClick={() => openImportModal('card')}
        />
    );

    const emptyCharacterBrowse = (
        <EmptyGhostCard
            variant="persona"
            icon="…"
            label="Browse"
            onClick={handleBrowseCharacters}
            title="Browse library characters"
        />
    );

    const characterEmptyRow = (
        <>
            {emptyCharacterCreate}
            {emptyCharacterImport}
            {emptyCharacterBrowse}
        </>
    );

    const lastFilledPersonaGroupId = (() => {
        if ((personasByWorld.get('__none') || []).length) return '__none';
        for (let i = personaWorldFilters.length - 1; i >= 0; i -= 1) {
            const id = personaWorldFilters[i].id;
            if ((personasByWorld.get(id) || []).length) return id;
        }
        return '';
    })();

    return (
        <div className="setup-wrap et-home-wrap">
            {!homeReady ? null : (
            <div
                className={`et-home-root${homeDragOver ? ' et-home-root--drop' : ''}`}
                onDragEnter={onHomeDragEnter}
                onDragLeave={onHomeDragLeave}
                onDragOver={onHomeDragOver}
                onDrop={onHomeDrop}
            >
                {homeDragOver ? (
                    <div className="et-home-drop-overlay" aria-hidden="true">
                        Drop card or chat
                    </div>
                ) : null}
                {isDemoMode && (
                    <div className="setup-demo-banner">
                        API offline.
                    </div>
                )}

                {catalogError ? <div className="et-home-banner et-home-banner--warn">{catalogError}</div> : null}

                {!hasAnyBackend ? (
                    <div className="et-home-banner et-home-banner--warn">
                        Add a key or start Ollama before you chat.
                        <GhostButton type="button" className="et-home-shelf__refresh" onClick={() => onNeedBackend?.()}>
                            Set up
                        </GhostButton>
                    </div>
                ) : null}

                {initError ? (
                    <div className="et-home-banner et-home-banner--err">
                        {initError}
                        <ModalCloseButton
                            className="et-home-banner__dismiss"
                            label="Dismiss"
                            onClick={onDismissInitError}
                        />
                    </div>
                ) : null}

                {launchingKey ? (
                    <p className="et-home-launch-status" role="status" aria-live="polite">
                        <EtInlineSpinner />
                        Opening chat…
                    </p>
                ) : null}

                {!resumeSnapshot ? (
                    <header className="et-home-hero">
                        <h1 className="et-home-hero__title">ElephantTavern</h1>
                        <p className="et-home-hero__lead">
                            Local AI roleplay with state that sticks.
                        </p>
                    </header>
                ) : null}

                {resumeSnapshot ? (
                    <section className="et-home-shelf" aria-labelledby="et-shelf-latest">
                        <div className="et-home-shelf__head">
                            <h2 id="et-shelf-latest" className="et-home-shelf__title">
                                Latest chat
                            </h2>
                        </div>
                        <div className="et-home-shelf__strip">
                            <HomeSessionCardShell
                                className="et-home-session-card-wrap--latest"
                                menuDisabled={launchBusy}
                                onRename={() =>
                                    openRenameSession(
                                        resumeSnapshot.session_id,
                                        String(resumeSnapshot.title || ''),
                                    )
                                }
                                onExport={() => runExportSession(resumeSnapshot.session_id)}
                                onDelete={() => confirmDeleteSession(resumeSnapshot.session_id)}
                            >
                                <HomeCardButton
                                    type="button"
                                    className="et-home-card et-home-card--recent et-home-card--latest"
                                    onClick={onResumeDeck}
                                    disabled={launchBusy}
                                >
                                    <div className="et-home-card__body">
                                        {resumePortrait ? (
                                            <div className="et-home-card__img" style={{ backgroundImage: `url(${resumePortrait})` }} />
                                        ) : (
                                            <div className="et-home-card__monogram">
                                                {sessionCardMonogram({
                                                    title: resumeSnapshot.title,
                                                    world: resumeSnapshot.world,
                                                    user_character: resumeSnapshot.user_character,
                                                    chat_mode: resumeSnapshot.chat_mode,
                                                })}
                                            </div>
                                        )}
                                    </div>
                                    {renderSessionCardInfo(resumeSnapshot)}
                                </HomeCardButton>
                            </HomeSessionCardShell>
                        </div>
                    </section>
                ) : null}

                {recentChats.length ? (
                    <section className="et-home-shelf" aria-labelledby="et-shelf-recent">
                        <div className="et-home-shelf__head">
                            <h2 id="et-shelf-recent" className="et-home-shelf__title">
                                Recent chats
                            </h2>
                            <div className="et-home-shelf__actions">
                                <GhostButton
                                    type="button"
                                    className="et-home-shelf__refresh"
                                    onClick={() => setChatsBrowseOpen(true)}
                                    title="Browse every saved chat"
                                >
                                    {allChats.length > recentChats.length
                                        ? `View all (${allChats.length})`
                                        : 'View all'}
                                </GhostButton>
                            </div>
                        </div>
                        <HomeShelfRail className="et-home-shelf__rail et-home-shelf__rail--scroll">
                            <div className="et-home-shelf__strip">
                                {visibleRecentChats.map((chat) => {
                                    const portrait = resolveSessionCardPortrait(chat, catalog, apiBase);
                                    return (
                                        <HomeSessionCardShell
                                            key={chat.session_id}
                                            className="et-home-session-card-wrap--recent"
                                            menuDisabled={launchBusy}
                                            onRename={() => openRenameSession(chat.session_id, chat.title)}
                                            onExport={() => runExportSession(chat.session_id)}
                                            onDelete={() => confirmDeleteSession(chat.session_id)}
                                        >
                                            <HomeCardButton
                                                type="button"
                                                className="et-home-card et-home-card--recent"
                                                disabled={launchBusy}
                                                onClick={() => gatedLoadSession(chat.session_id)}
                                            >
                                                <div className="et-home-card__body">
                                                    {portrait ? (
                                                        <div className="et-home-card__img" style={{ backgroundImage: `url(${portrait})` }} />
                                                    ) : (
                                                        <div className="et-home-card__monogram">
                                                            {sessionCardMonogram(chat)}
                                                        </div>
                                                    )}
                                                </div>
                                                {renderSessionCardInfo(chat)}
                                            </HomeCardButton>
                                        </HomeSessionCardShell>
                                    );
                                })}
                            </div>
                        </HomeShelfRail>
                    </section>
                ) : null}

                <section className="et-home-shelf et-home-shelf--worlds" aria-labelledby="et-shelf-worlds" data-et-tour="home-worlds">
                    <div className="et-home-shelf__head">
                        <h2 id="et-shelf-worlds" className="et-home-shelf__title">
                            Worlds
                        </h2>
                        <div className="et-home-shelf__actions">
                            <GhostButton
                                type="button"
                                className="et-home-shelf__refresh"
                                onClick={refreshLibrary}
                                disabled={loading || catalogRefreshing}
                                title="Reload shelf"
                            >
                                {catalogRefreshing ? 'Refreshing…' : 'Refresh library'}
                            </GhostButton>
                            {userWorlds.length ? (
                                <GhostButton
                                    type="button"
                                    className="et-home-shelf__refresh"
                                    onClick={() => setWorldsBrowseOpen(true)}
                                    title="Browse every world"
                                >
                                    {viewAllLabel(userWorlds.length, visibleWorlds.length)}
                                </GhostButton>
                            ) : null}
                        </div>
                    </div>
                    <HomeShelfRail className="et-home-shelf__rail et-home-shelf__rail--scroll et-home-shelf__rail--worlds">
                        <div className="et-home-shelf__strip">
                            {userWorlds.length ? (
                                visibleWorlds.map((w) => {
                                    const cover = worldCoverUrl(w.cover_image, apiBase);
                                    const monogram = w.display_name?.substring(0, 1).toUpperCase() || '?';
                                    const techCount = w.technique_count ?? 0;
                                    const loreCount = w.lore_entry_count ?? 0;
                                    const prefs = loadDeployPrefs(w.id);
                                    const lastPlayer = deployPlayerLabel(catalog, w.id, prefs);
                                    return (
                                        <HomeCardButton
                                            key={w.id}
                                            type="button"
                                            className="et-home-card et-home-card--world"
                                            disabled={launchBusy}
                                            onClick={() => openWorldDeploy(w)}
                                        >
                                                <div className="et-home-card__body">
                                                    {cover ? (
                                                        <div className="et-home-card__img" style={{ backgroundImage: `url(${cover})` }} />
                                                    ) : (
                                                        <div className="et-home-card__monogram">{monogram}</div>
                                                    )}
                                                </div>
                                                <div className="et-home-card__info">
                                                    <span className="et-home-card__title">{w.display_name}</span>
                                                    <span className="et-home-card__meta">
                                                        {worldCardCharacterLabel(w.entity_count)}
                                                    </span>
                                                    {lastPlayer ? (
                                                        <span className="et-home-card__sub">
                                                            Last as {lastPlayer}
                                                        </span>
                                                    ) : (
                                                        <span className="et-home-card__sub">
                                                            {joinList([
                                                                `${techCount} techniques`,
                                                                `${loreCount} lore entries`,
                                                            ])}
                                                        </span>
                                                    )}
                                                </div>
                                            </HomeCardButton>
                                    );
                                })
                            ) : (
                                <>
                                    {emptyWorldNew}
                                    {emptyWorldImport}
                                </>
                            )}
                            {userWorlds.length > 0 ? emptyWorldAdd : null}
                        </div>
                    </HomeShelfRail>
                    <ShelfMoreButton
                        items={userWorlds}
                        expanded={Boolean(expandedShelves.worlds)}
                        narrow={narrow}
                        onToggle={() => toggleShelf('worlds')}
                    />
                </section>

                <section
                    className="et-home-shelf"
                    aria-labelledby="et-shelf-personas"
                    data-et-tour="home-characters"
                >
                    <div className="et-home-shelf__head">
                        <h2 id="et-shelf-personas" className="et-home-shelf__title">
                            Characters
                        </h2>
                        <div className="et-home-shelf__actions">
                            <GhostButton
                                type="button"
                                className="et-home-shelf__refresh"
                                onClick={() => openImportModal('card')}
                                title="Card or chat"
                            >
                                Import
                            </GhostButton>
                            {sortedPersonas.length > 0 ? (
                                <GhostButton
                                    type="button"
                                    className="et-home-shelf__refresh"
                                    onClick={handleBrowseCharacters}
                                    title="Browse every character"
                                >
                                    {viewAllLabel(sortedPersonas.length, visiblePersonas.length)}
                                </GhostButton>
                            ) : null}
                            {sortedPersonas.length > 0 ? (
                                <CustomSelect
                                    value={activePersonaWorld}
                                    onChange={setActivePersonaWorld}
                                    options={worldFilterOptions}
                                    className="et-home-world-select"
                                    placeholder="Filter by world"
                                    aria-label="Filter characters by world"
                                />
                            ) : null}
                        </div>
                    </div>
                    {activePersonaWorld === 'all' ? (
                        <div className="et-home-personas-by-world">
                            {personaWorldFilters.map((f) =>
                                renderPersonaGroup(
                                    f.id,
                                    f.label,
                                    personasByWorld.get(f.id) || [],
                                    lastFilledPersonaGroupId === f.id,
                                ),
                            )}
                            {renderPersonaGroup(
                                '__none',
                                'Other',
                                personasByWorld.get('__none') || [],
                                lastFilledPersonaGroupId === '__none',
                            )}
                            {!sortedPersonas.length ? (
                                <HomeShelfRail className="et-home-shelf__rail et-home-shelf__rail--tall et-home-shelf__rail--scroll">
                                    <div className="et-home-shelf__strip">{characterEmptyRow}</div>
                                </HomeShelfRail>
                            ) : null}
                        </div>
                    ) : (
                        <>
                            <HomeShelfRail className="et-home-shelf__rail et-home-shelf__rail--tall et-home-shelf__rail--scroll">
                                <div className="et-home-shelf__strip">
                                    {visiblePersonas.length ? (
                                        <>
                                            {previewShelf(visiblePersonas, {
                                                narrow,
                                                expanded: Boolean(expandedShelves[`chars-filter:${activePersonaWorld}`]),
                                            }).map(renderPersonaCard)}
                                            {emptyCharacterImport}
                                        </>
                                    ) : (
                                        characterEmptyRow
                                    )}
                                </div>
                            </HomeShelfRail>
                            <ShelfMoreButton
                                items={visiblePersonas}
                                expanded={Boolean(expandedShelves[`chars-filter:${activePersonaWorld}`])}
                                narrow={narrow}
                                onToggle={() => toggleShelf(`chars-filter:${activePersonaWorld}`)}
                            />
                        </>
                    )}
                </section>
            </div>
            )}

            {charSetupWorld ? (
                <div className="et-home-deploy-overlay" role="dialog" aria-modal="true">
                    <button
                        type="button"
                        className="et-home-deploy-backdrop"
                        onClick={() => setCharSetupWorld(null)}
                        aria-label="Close"
                    />
                    <div className="et-home-deploy-panel et-home-deploy-panel--world">
                        <div className="et-home-deploy-head">
                            <h2 className="et-home-deploy-title">
                                Set up character, {charSetupWorld.display_name || charSetupWorld.id}
                            </h2>
                            <ModalCloseButton onClick={() => setCharSetupWorld(null)} />
                        </div>
                        <section className="et-home-deploy-section">
                            {(catalog.library_personas || []).length ? (
                                <div className="et-home-deploy-npc-list">
                                    {(catalog.library_personas || []).map((p) => (
                                        <GhostButton
                                            key={p.char_id || p.char_key}
                                            type="button"
                                            className="et-home-deploy-npc-row"
                                            onClick={() => {
                                                const pid = String(p.char_id || p.char_key || '');
                                                const wid = String(charSetupWorld.id || '').toLowerCase();
                                                onStudioOpenPersonaInstance?.(wid, pid);
                                                setCharSetupWorld(null);
                                            }}
                                        >
                                            <span className="et-home-deploy-npc-name">{p.name || p.char_id}</span>
                                        </GhostButton>
                                    ))}
                                </div>
                            ) : (
                                <GhostButton type="button" onClick={() => { onStudioForgePersona?.(); setCharSetupWorld(null); }}>
                                    Create a persona in Studio →
                                </GhostButton>
                            )}
                        </section>
                    </div>
                </div>
            ) : null}
            {browseOpen ? (
                <CharacterBrowseModal
                    personas={sortedPersonas}
                    worlds={catalog.worlds}
                    apiBase={apiBase}
                    worldId={browseWorldId}
                    worldLabel={browseWorldLabel}
                    menuDisabled={launchBusy}
                    onClose={() => {
                        setBrowseOpen(false);
                        setBrowseWorldId('');
                        setBrowseWorldLabel('');
                    }}
                    onPick={handleBrowsePick}
                    onEdit={(p) => {
                        setBrowseOpen(false);
                        setBrowseWorldId('');
                        setBrowseWorldLabel('');
                        onEditPersonaInStudio(p);
                    }}
                    onDelete={confirmDeletePersona}
                />
            ) : null}
            {worldsBrowseOpen ? (
                <WorldsBrowseModal
                    worlds={userWorlds}
                    catalog={catalog}
                    apiBase={apiBase}
                    menuDisabled={launchBusy}
                    onClose={() => setWorldsBrowseOpen(false)}
                    onPick={(w) => {
                        setWorldsBrowseOpen(false);
                        openWorldDeploy(w);
                    }}
                />
            ) : null}
            {chatsBrowseOpen ? (
                <RecentChatsModal
                    chats={allChats}
                    getPortrait={(chat) => resolveSessionCardPortrait(chat, catalog, apiBase)}
                    renderInfo={renderSessionCardInfo}
                    monogram={sessionCardMonogram}
                    menuDisabled={launchBusy}
                    onClose={() => setChatsBrowseOpen(false)}
                    onOpen={(sid) => {
                        setChatsBrowseOpen(false);
                        gatedLoadSession(sid);
                    }}
                    onRename={openRenameSession}
                    onExport={runExportSession}
                    onDelete={confirmDeleteSession}
                />
            ) : null}
            <CharacterImportModal
                apiBase={apiBase}
                open={importOpen}
                onClose={() => {
                    setImportOpen(false);
                    setImportFile(null);
                    onTalkAfterCardImportHandled?.();
                }}
                defaultWorldId="standalone"
                worlds={catalog.worlds}
                initialFile={importFile}
                initialTab={importTab}
                onImported={afterCardImported}
                onImportedChat={afterChatImported}
                onImportedFolder={async (data) => {
                    await Promise.all([fetchCatalog(), refetchSessions?.()]);
                    const nCards = data?.counts?.cards || 0;
                    const nChats = data?.counts?.chats || 0;
                    notify(
                        `Brought ${nCards} ${nCards === 1 ? 'person' : 'people'} and ${nChats} ${nChats === 1 ? 'chat' : 'chats'}. The import screen lists what stayed behind.`,
                        'success',
                    );
                    const sessions = Array.isArray(data?.chats) ? data.chats : [];
                    if (sessions.length) {
                        void promptAndScanImportedChats(apiBase, sessions, { confirm: modalConfirm, notify });
                    }
                }}
            />
            {deploy?.mode === 'world' ? (
                <DeploymentPanel
                    apiBase={apiBase}
                    mode="world"
                    world={deploy.world}
                    catalog={catalog}
                    savedSessions={savedSessions}
                    onClose={() => setDeploy(null)}
                    onResumeSession={gatedLoadSession}
                    onLaunchInit={(overrides) => {
                        if (!ensureBackend()) return;
                        launchFromHome(overrides);
                    }}
                    onEditWorld={onEditWorldInStudio}
                    onEditPersona={onEditPersonaInStudio}
                    onCreatePersona={onStudioForgePersona}
                />
            ) : null}
            {deploy?.mode === 'persona' ? (
                <DeploymentPanel
                    apiBase={apiBase}
                    mode="persona"
                    persona={deploy.persona}
                    catalog={catalog}
                    savedSessions={savedSessions}
                    onClose={() => setDeploy(null)}
                    onResumeSession={gatedLoadSession}
                    onLaunchInit={(overrides) => {
                        if (!ensureBackend()) return;
                        launchFromHome(overrides);
                    }}
                    onEditWorld={onEditWorldInStudio}
                    onEditPersona={onEditPersonaInStudio}
                    onCreatePersona={onStudioForgePersona}
                />
            ) : null}
        </div>
    );
}

export default memo(HomeScreen);
