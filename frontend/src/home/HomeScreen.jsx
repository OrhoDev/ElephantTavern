import './home.css';
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { useNotifications } from '../context/NotificationContext';
import HomeShelfRail from './HomeShelfRail';
import HomeSessionCardShell from './HomeSessionCardMenu';
import DeploymentPanel from './DeploymentPanel';
import CustomSelect from '../components/ui/CustomSelect';
import GhostButton from '../components/ui/GhostButton';
import HomeCardButton from '../components/ui/HomeCardButton';
import PrimaryButton from '../components/ui/PrimaryButton';
import WelcomeStart from './WelcomeStart';
import CharacterBrowseModal from './CharacterBrowseModal';
import { joinList } from '../utils/inlineText';
import { resolvePortraitUrl } from '../utils/portraitUrl';
import { buildQuickDeployOverrides, persistQuickDeployPrefs } from '../utils/quickDeployWorld';
import { deployPlayerLabel, loadDeployPrefs, sessionsForWorld } from '../utils/deployPrefs';

const LS_MRU_WORLDS = 'et_home_mru_worlds';
const LS_MRU_PERSONAS = 'et_home_mru_personas';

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

function sortPersonasByMru(personas, order) {
    const pid = (p) => `${p.world_id}::${p.char_key}`;
    const pos = (p) => {
        const i = order.indexOf(pid(p));
        return i === -1 ? 10000 : i;
    };
    return [...(personas || [])].sort((a, b) => pos(a) - pos(b));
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

function renderSessionCardInfo(chat) {
    if (isCharacterDmSession(chat)) {
        const { rpName, charName } = characterDmCardTitles(chat);
        return (
            <div className="et-home-card__info">
                <span className="et-home-card__title">{rpName}</span>
                {charName ? <span className="et-home-card__meta">{charName}</span> : null}
            </div>
        );
    }
    return (
        <div className="et-home-card__info">
            <span className="et-home-card__title">{chat.title}</span>
            <span className="et-home-card__meta">{displayWorldSlug(chat.world)}</span>
        </div>
    );
}

function worldCardCharacterLabel(count) {
    const n = Number(count) || 0;
    return n === 1 ? '1 character' : `${n} characters`;
}

function sessionCardMonogram(chat) {
    if (isCharacterDmSession(chat)) {
        return String(chat?.title || '?').substring(0, 2).toUpperCase();
    }
    return String(chat?.user_character || chat?.title || '?').substring(0, 2).toUpperCase();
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

export default function HomeScreen({
    apiBase,
    savedSessions,
    loadSession,
    launchFromHome,
    setWorldName: _setWorldName,
    setRosterNonce: _setRosterNonce,
    isDemoMode,
    degradedHealthMessage = null,
    onDismissDegradedHealth = () => {},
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
    onStudioImportCharacter,
    onQuickStartComplete,
    initialCatalog,
    initialHydrated,
    onCatalogLoaded,
    onConfigureKeys,
    pendingWorldDeployId = null,
    onPendingWorldDeployHandled,
}) {
    const { notify, confirm: modalConfirm, prompt: modalPrompt } = useNotifications();
    const [catalog, setCatalog] = useState(
        initialCatalog || { worlds: [], personas: [], library_personas: [], resume: null },
    );
    const [catalogError, setCatalogError] = useState('');
    const [catalogHydrated, setCatalogHydrated] = useState(initialHydrated || false);
    const [deploy, setDeploy] = useState(null);
    const [charSetupWorld, setCharSetupWorld] = useState(null);
    const [browseOpen, setBrowseOpen] = useState(false);
    const [activePersonaWorld, setActivePersonaWorld] = useState('all');
    const [catalogRefreshing, setCatalogRefreshing] = useState(false);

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
            return true;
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

    const mruW = readMru(LS_MRU_WORLDS);
    const mruP = readMru(LS_MRU_PERSONAS);

    const sortedWorlds = useMemo(() => {
        const mruSorted = sortWorldsByMru(catalog.worlds, mruW);
        const featured = mruSorted.filter((w) => w.featured);
        const rest = mruSorted.filter((w) => !w.featured);
        return [...featured, ...rest];
    }, [catalog.worlds, mruW]);
    const sortedPersonas = useMemo(
        () => sortPersonasByMru(catalog.personas, mruP),
        [catalog.personas, mruP],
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
            .filter((x) => x.count > 0);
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

    const renderPersonaCard = (p) => {
        const portrait = catalogPersonaImageUrl(p, apiBase);
        const initials =
            p.name
                ?.split(' ')
                .map((n) => n[0])
                .join('')
                .substring(0, 2)
                .toUpperCase() || '?';
        return (
            <HomeCardButton
                key={`${p.world_id}::${p.char_key}`}
                type="button"
                className="et-home-card et-home-card--persona"
                onClick={() => openPersonaDeploy(p)}
            >
                <div className="et-home-card__body">
                    {portrait ? (
                        <div className="et-home-card__img" style={{ backgroundImage: `url(${portrait})` }} />
                    ) : (
                        <div className="et-home-card__monogram">{initials}</div>
                    )}
                </div>
                <div className="et-home-card__info">
                    <span className="et-home-card__title">{p.name}</span>
                    <span className="et-home-card__sub">{personaCardSubtitle(p, catalog.worlds)}</span>
                </div>
            </HomeCardButton>
        );
    };

    useEffect(() => {
        if (activePersonaWorld === 'all') return;
        if (!personaWorldFilters.some((f) => f.id === activePersonaWorld)) {
            setActivePersonaWorld('all');
        }
    }, [activePersonaWorld, personaWorldFilters]);

    const openWorldDeploy = (w) => {
        bumpMru(LS_MRU_WORLDS, w.id);
        setDeploy({ mode: 'world', world: w });
    };

    useEffect(() => {
        const wid = String(pendingWorldDeployId || '').trim().toLowerCase();
        if (!wid || !catalogHydrated) return;
        const w = (catalog?.worlds || []).find((x) => String(x.id || '').toLowerCase() === wid);
        if (w) {
            openWorldDeploy(w);
            onPendingWorldDeployHandled?.();
        }
    }, [pendingWorldDeployId, catalogHydrated, catalog?.worlds, onPendingWorldDeployHandled]);

    const quickPlayWorld = useCallback((w) => {
        bumpMru(LS_MRU_WORLDS, w.id);
        const overrides = buildQuickDeployOverrides({
            world: w,
            catalog,
            savedSessions,
        });
        if (!overrides) {
            setDeploy({ mode: 'world', world: w });
            return;
        }
        persistQuickDeployPrefs(w, overrides);
        launchFromHome(overrides);
    }, [catalog, savedSessions, launchFromHome]);

    const continueWorldSession = useCallback((w) => {
        const rows = sessionsForWorld(savedSessions, w?.id);
        const sid = String(rows[0]?.session_id || '').trim();
        if (sid) loadSession(sid);
    }, [savedSessions, loadSession]);

    const openPersonaDeploy = (p) => {
        bumpMru(LS_MRU_PERSONAS, `${p.world_id}::${p.char_key}`);
        setDeploy({ mode: 'persona', persona: p });
    };

    const handleBrowseCharacters = () => {
        if (!sortedPersonas.length) {
            onStudioImportCharacter?.('standalone');
            return;
        }
        setBrowseOpen(true);
    };

    const handleBrowsePick = (p) => {
        setBrowseOpen(false);
        openPersonaDeploy(p);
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
        loadSession(resumeSnapshot.session_id);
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
    const recentChats = useMemo(() => {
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
                user_character: String(s?.user_character || ''),
                chat_mode: String(s?.chat_mode || ''),
                target_character_id: String(s?.target_character_id || ''),
                target_world_id: String(s?.target_world_id || ''),
                sandbox_world_id: String(s?.sandbox_world_id || ''),
                source_world_id: String(s?.source_world_id || ''),
                turn_count: s?.turn_log_count ?? s?.turn_count ?? 0,
                is_branch: Boolean(s?.is_branch),
                branch_point_turn: s?.branch_point_turn ?? null,
            });
            if (out.length >= 24) break;
        }
        return out;
    }, [savedSessions]);

    const userWorlds = useMemo(
        () => sortedWorlds.filter(isUserWorld),
        [sortedWorlds],
    );

    const isLibraryEmpty = catalogHydrated && userWorlds.length === 0 && sortedPersonas.length === 0;
    const showWelcomePanel =
        catalogHydrated && recentChats.length === 0 && !resumeSnapshot && typeof onQuickStartComplete === 'function';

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
            label="Import card"
            onClick={() => onStudioImportCharacter?.('standalone')}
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

    return (
        <div className="setup-wrap et-home-wrap">
            <div className="et-home-root">
                {degradedHealthMessage ? (
                    <div className="setup-health-banner" role="status">
                        <span className="setup-health-banner__text">{degradedHealthMessage}</span>
                        {onConfigureKeys && (
                            <GhostButton
                                type="button"
                                className="setup-health-banner__configure"
                                onClick={onConfigureKeys}
                                style={{
                                    marginLeft: '12px',
                                    textDecoration: 'underline',
                                    fontSize: '13px',
                                    fontWeight: '500',
                                    opacity: 0.9,
                                }}
                            >
                                Configure keys
                            </GhostButton>
                        )}
                        <GhostButton
                            type="button"
                            className="setup-health-banner__dismiss"
                            onClick={onDismissDegradedHealth}
                        >
                            ×
                        </GhostButton>
                    </div>
                ) : null}

                {isDemoMode && (
                    <div className="setup-demo-banner">
                        API offline.
                    </div>
                )}

                {catalogError ? <div className="et-home-banner et-home-banner--warn">{catalogError}</div> : null}

                {initError ? (
                    <div className="et-home-banner et-home-banner--err">
                        {initError}
                        <GhostButton type="button" className="et-home-banner__dismiss" onClick={onDismissInitError}>
                            ×
                        </GhostButton>
                    </div>
                ) : null}

                {!catalogHydrated ? (
                    <header className="et-home-deck et-home-deck--placeholder" aria-busy="true" aria-label="Loading library" />
                ) : resumeSnapshot ? (
                    <section className="et-home-shelf" aria-labelledby="et-shelf-latest">
                        <div className="et-home-shelf__head">
                            <h2 id="et-shelf-latest" className="et-home-shelf__title">
                                Latest chat
                            </h2>
                        </div>
                        <div className="et-home-shelf__strip">
                            <HomeSessionCardShell
                                className="et-home-session-card-wrap--latest"
                                menuDisabled={loading}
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
                                    disabled={loading}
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
                ) : showWelcomePanel ? (
                    <header
                        className="et-home-deck et-home-deck--welcome"
                        style={{
                            background: 'none',
                            border: 'none',
                            minHeight: 'auto',
                            maxHeight: 'none',
                            height: 'auto',
                            alignItems: 'center',
                            textAlign: 'center',
                            padding: '1.5rem 0 0.25rem 0',
                        }}
                    >
                        <h1
                            className="et-home-deck__title et-home-deck__title--sm"
                            style={{
                                margin: 0,
                                fontSize: '2.25rem',
                                fontWeight: 800,
                                letterSpacing: '-0.025em',
                                color: 'var(--foreground)',
                            }}
                        >
                            Welcome to ElephantTavern
                        </h1>
                        <p className="et-home-deck__subtitle">Paste a SillyTavern card or pick a world — depth runs automatically.</p>
                    </header>
                ) : (
                    <header className="et-home-deck" style={{ background: 'none', border: 'none', minHeight: 'auto', maxHeight: 'none', height: 'auto', alignItems: 'center', textAlign: 'center', padding: '1.5rem 0 0.5rem 0' }}>
                        <h1 className="et-home-deck__title et-home-deck__title--sm" style={{ margin: 0, fontSize: '2.25rem', fontWeight: 800, letterSpacing: '-0.025em', color: 'var(--foreground)' }}>Welcome back</h1>
                    </header>
                )}

                {showWelcomePanel ? (
                    <WelcomeStart
                        apiBase={apiBase}
                        onImportComplete={onQuickStartComplete}
                        loading={loading}
                    />
                ) : null}

                {recentChats.length ? (
                    <section className="et-home-shelf" aria-labelledby="et-shelf-recent">
                        <div className="et-home-shelf__head">
                            <h2 id="et-shelf-recent" className="et-home-shelf__title">
                                Recent chats
                            </h2>
                        </div>
                        <HomeShelfRail className="et-home-shelf__rail et-home-shelf__rail--scroll">
                            <div className="et-home-shelf__strip">
                                {recentChats.map((chat) => {
                                    const portrait = resolveSessionCardPortrait(chat, catalog, apiBase);
                                    return (
                                        <HomeSessionCardShell
                                            key={chat.session_id}
                                            className="et-home-session-card-wrap--recent"
                                            menuDisabled={loading}
                                            onRename={() => openRenameSession(chat.session_id, chat.title)}
                                            onExport={() => runExportSession(chat.session_id)}
                                            onDelete={() => confirmDeleteSession(chat.session_id)}
                                        >
                                            <HomeCardButton
                                                type="button"
                                                className="et-home-card et-home-card--recent"
                                                onClick={() => loadSession(chat.session_id)}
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

                <section className="et-home-shelf et-home-shelf--worlds" aria-labelledby="et-shelf-worlds">
                    <div className="et-home-shelf__head">
                        <h2 id="et-shelf-worlds" className="et-home-shelf__title">
                            Worlds
                            {showWelcomePanel ? (
                                <span className="et-home-shelf__badge">Advanced</span>
                            ) : null}
                        </h2>
                        <GhostButton
                            type="button"
                            className="et-home-shelf__refresh"
                            onClick={refreshLibrary}
                            disabled={loading || catalogRefreshing}
                            title="Reload shelf"
                        >
                            {catalogRefreshing ? 'Refreshing…' : 'Refresh library'}
                        </GhostButton>
                    </div>
                    <HomeShelfRail className="et-home-shelf__rail et-home-shelf__rail--scroll et-home-shelf__rail--worlds">
                        <div className="et-home-shelf__strip">
                            {userWorlds.length ? (
                                userWorlds.map((w) => {
                                    const cover = worldCoverUrl(w.cover_image, apiBase);
                                    const monogram = w.display_name?.substring(0, 1).toUpperCase() || '?';
                                    const techCount = w.technique_count ?? 0;
                                    const loreCount = w.lore_entry_count ?? 0;
                                    const prefs = loadDeployPrefs(w.id);
                                    const lastPlayer = deployPlayerLabel(catalog, w.id, prefs);
                                    const worldSessions = sessionsForWorld(savedSessions, w.id);
                                    const hasContinue = worldSessions.length > 0;
                                    return (
                                        <div key={w.id} className="et-home-world-card-slot">
                                            <HomeCardButton
                                                type="button"
                                                className={`et-home-card et-home-card--world${w.featured ? ' et-home-card--featured' : ''}`}
                                                onClick={() => quickPlayWorld(w)}
                                            >
                                                <div className="et-home-card__body">
                                                    {cover ? (
                                                        <div className="et-home-card__img" style={{ backgroundImage: `url(${cover})` }} />
                                                    ) : (
                                                        <div className="et-home-card__monogram">{monogram}</div>
                                                    )}
                                                    {w.featured ? (
                                                        <span className="et-home-card__badge">Try demo</span>
                                                    ) : null}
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
                                            <div className="et-home-world-card-actions">
                                                {hasContinue ? (
                                                    <GhostButton
                                                        type="button"
                                                        className="et-home-world-play"
                                                        onClick={() => continueWorldSession(w)}
                                                        title={`Continue ${w.display_name}`}
                                                    >
                                                        Continue
                                                    </GhostButton>
                                                ) : null}
                                                <GhostButton
                                                    type="button"
                                                    className="et-home-world-play"
                                                    onClick={() => quickPlayWorld(w)}
                                                >
                                                    Play
                                                </GhostButton>
                                                <GhostButton
                                                    type="button"
                                                    className="et-home-world-customize"
                                                    onClick={() => openWorldDeploy(w)}
                                                >
                                                    Customize
                                                </GhostButton>
                                                {typeof onStudioOpenPersonaInstance === 'function' ? (
                                                    <GhostButton
                                                        type="button"
                                                        className="et-home-world-import"
                                                        onClick={() => setCharSetupWorld(w)}
                                                        title={`Set up your character in ${w.display_name || w.id}`}
                                                    >
                                                        Set up character
                                                    </GhostButton>
                                                ) : null}
                                                {typeof onStudioImportCharacter === 'function' ? (
                                                    <GhostButton
                                                        type="button"
                                                        className="et-home-world-import"
                                                        onClick={() => onStudioImportCharacter(String(w.id).toLowerCase())}
                                                        title={`Import character into ${w.display_name || w.id}`}
                                                    >
                                                        Import character
                                                    </GhostButton>
                                                ) : null}
                                            </div>
                                        </div>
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
                </section>

                <section className="et-home-shelf" aria-labelledby="et-shelf-personas">
                    <div className="et-home-shelf__head">
                        <h2 id="et-shelf-personas" className="et-home-shelf__title">
                            Characters
                        </h2>
                        {sortedPersonas.length > 0 ? (
                            <GhostButton
                                type="button"
                                className="et-home-shelf__refresh"
                                onClick={handleBrowseCharacters}
                                title="Browse all characters"
                            >
                                Browse all
                            </GhostButton>
                        ) : null}
                        {sortedPersonas.length > 0 ? (
                            <div
                                className="et-home-shelf__filter-wrap"
                                role="group"
                                aria-labelledby="et-persona-world-filter-label"
                            >
                                <span className="et-home-shelf__filter-label" id="et-persona-world-filter-label">
                                    World
                                </span>
                                <CustomSelect
                                    value={activePersonaWorld}
                                    onChange={setActivePersonaWorld}
                                    options={worldFilterOptions}
                                    className="et-home-world-select"
                                    placeholder="Filter by world"
                                />
                            </div>
                        ) : null}
                    </div>
                    {activePersonaWorld === 'all' ? (
                        <div className="et-home-personas-by-world">
                            {personaWorldFilters.map((f) => {
                                const list = personasByWorld.get(f.id) || [];
                                if (!list.length) return null;
                                return (
                                    <div key={f.id} className="et-home-personas-world">
                                        <div className="et-home-personas-world__head">
                                            <h3 className="et-home-personas-world__title">{f.label}</h3>
                                            <span className="et-home-personas-world__meta">
                                                {list.length} character{list.length === 1 ? '' : 's'}
                                            </span>
                                        </div>
                                        <HomeShelfRail className="et-home-shelf__rail et-home-shelf__rail--tall et-home-shelf__rail--scroll">
                                            <div className="et-home-shelf__strip">{list.map(renderPersonaCard)}</div>
                                        </HomeShelfRail>
                                    </div>
                                );
                            })}
                            {(personasByWorld.get('__none') || []).length > 0 ? (
                                <div className="et-home-personas-world">
                                    <div className="et-home-personas-world__head">
                                        <h3 className="et-home-personas-world__title">Other</h3>
                                        <span className="et-home-personas-world__meta">
                                            {(personasByWorld.get('__none') || []).length} character
                                            {(personasByWorld.get('__none') || []).length === 1 ? '' : 's'}
                                        </span>
                                    </div>
                                    <HomeShelfRail className="et-home-shelf__rail et-home-shelf__rail--tall et-home-shelf__rail--scroll">
                                        <div className="et-home-shelf__strip">
                                            {(personasByWorld.get('__none') || []).map(renderPersonaCard)}
                                        </div>
                                    </HomeShelfRail>
                                </div>
                            ) : null}
                            {!sortedPersonas.length ? (
                                <HomeShelfRail className="et-home-shelf__rail et-home-shelf__rail--tall et-home-shelf__rail--scroll">
                                    <div className="et-home-shelf__strip">{characterEmptyRow}</div>
                                </HomeShelfRail>
                            ) : null}
                        </div>
                    ) : (
                        <HomeShelfRail className="et-home-shelf__rail et-home-shelf__rail--tall et-home-shelf__rail--scroll">
                            <div className="et-home-shelf__strip">
                                {visiblePersonas.length ? visiblePersonas.map(renderPersonaCard) : characterEmptyRow}
                            </div>
                        </HomeShelfRail>
                    )}
                </section>
            </div>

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
                                Set up character — {charSetupWorld.display_name || charSetupWorld.id}
                            </h2>
                            <GhostButton
                                type="button"
                                className="et-home-deploy-close et-icon-action"
                                onClick={() => setCharSetupWorld(null)}
                                aria-label="Close"
                            >
                                ×
                            </GhostButton>
                        </div>
                        <section className="et-home-deploy-section">
                            <p className="et-home-deploy-hint">Pick a persona to configure world mechanics before you play.</p>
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
                    onClose={() => setBrowseOpen(false)}
                    onPick={handleBrowsePick}
                />
            ) : null}
            {deploy?.mode === 'world' ? (
                <DeploymentPanel
                    apiBase={apiBase}
                    mode="world"
                    world={deploy.world}
                    catalog={catalog}
                    savedSessions={savedSessions}
                    onClose={() => setDeploy(null)}
                    onResumeSession={loadSession}
                    onLaunchInit={(overrides) => {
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
                    onResumeSession={loadSession}
                    onLaunchInit={(overrides) => {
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
