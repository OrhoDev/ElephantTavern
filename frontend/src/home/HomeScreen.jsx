import './home.css';
import { useCallback, useEffect, useMemo, useState } from 'react';
import DeploymentPanel from './DeploymentPanel';
import GhostButton from '../components/ui/GhostButton';
import HomeCardButton from '../components/ui/HomeCardButton';
import PrimaryButton from '../components/ui/PrimaryButton';
import SpringScrollList from '../components/ui/SpringScrollList';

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

function portraitUrl(worldId, charKey, apiBase) {
    const w = String(worldId || '').trim();
    const c = String(charKey || '').trim();
    if (!w || !c) return '';
    const base = apiBase.replace(/\/$/, '');
    return `${base}/api/studio/portrait?world_id=${encodeURIComponent(w)}&char_id=${encodeURIComponent(c)}`;
}

function worldCoverUrl(coverImage, apiBase) {
    if (!coverImage) return '';
    if (coverImage.startsWith('http') || coverImage.startsWith('data:')) {
        return coverImage;
    }
    const base = apiBase.replace(/\/$/, '');
    return `${base}${coverImage.startsWith('/') ? '' : '/'}${coverImage}`;
}

export default function HomeScreen({
    apiBase,
    savedSessions,
    loadSession,
    launchFromHome,
    setSetupRoute: _setSetupRoute,
    setWorldName: _setWorldName,
    setRosterNonce: _setRosterNonce,
    isDemoMode,
    degradedHealthMessage = null,
    onDismissDegradedHealth = () => {},
    initError = '',
    onDismissInitError = () => {},
    loading,
    onStudioOpenWorld,
    onStudioOpenCharacter,
    onStudioOpenSection: _onStudioOpenSection,
    onStudioForgeWorld,
    onStudioForgeCharacter,
    onStudioForgePersona,
}) {
    const [catalog, setCatalog] = useState({ worlds: [], personas: [], resume: null });
    const [catalogError, setCatalogError] = useState('');
    const [deploy, setDeploy] = useState(null);
    const [activePersonaWorld, setActivePersonaWorld] = useState('all');

    const fetchCatalog = useCallback(async () => {
        setCatalogError('');
        try {
            const r = await fetch(`${apiBase}/api/home/catalog`, { signal: AbortSignal.timeout(15000) });
            if (!r.ok) {
                const t = await r.text();
                throw new Error(t || `HTTP ${r.status}`);
            }
            const d = await r.json();
            setCatalog({
                worlds: Array.isArray(d.worlds) ? d.worlds : [],
                personas: Array.isArray(d.personas) ? d.personas : [],
                resume: d.resume || null,
            });
        } catch {
            setCatalogError("Couldn’t load the library catalog. Is the API running?");
        }
    }, [apiBase]);

    useEffect(() => {
        fetchCatalog();
    }, [fetchCatalog]);

    const mruW = readMru(LS_MRU_WORLDS);
    const mruP = readMru(LS_MRU_PERSONAS);

    const sortedWorlds = useMemo(
        () => sortWorldsByMru(catalog.worlds, mruW),
        [catalog.worlds, mruW],
    );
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
        const labels = new Map((catalog.worlds || []).map((w) => [String(w.id || '').trim(), String(w.display_name || w.id || '').trim()]));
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

    const openPersonaDeploy = (p) => {
        bumpMru(LS_MRU_PERSONAS, `${p.world_id}::${p.char_key}`);
        setDeploy({ mode: 'persona', persona: p });
    };

    const onEditWorldInStudio = (worldId) => {
        onStudioOpenWorld?.(worldId);
    };

    const onEditPersonaInStudio = (persona) => {
        if (!persona?.world_id || !persona?.char_key) return;
        onStudioOpenCharacter?.(persona.world_id, persona.char_key);
    };

    const resumeSnapshot = catalog.resume;
    const resumePersona = useMemo(() => {
        if (!resumeSnapshot) return null;
        const targetWorld = String(resumeSnapshot.world || '').toLowerCase();
        const targetUser = String(resumeSnapshot.user_character || '').toLowerCase().trim();
        if (!targetWorld || !targetUser) return null;
        return (catalog.personas || []).find((p) => {
            if (String(p.world_id || '').toLowerCase() !== targetWorld) return false;
            const key = String(p.char_key || '').toLowerCase();
            const nm = String(p.name || '').toLowerCase();
            return targetUser === key || targetUser === nm || (nm && (targetUser.includes(nm) || nm.includes(targetUser)));
        });
    }, [catalog.personas, resumeSnapshot]);
    const resumePortrait = resumePersona ? portraitUrl(resumePersona.world_id, resumePersona.char_key, apiBase) : '';

    const onResumeDeck = () => {
        if (!resumeSnapshot?.session_id) return;
        loadSession(resumeSnapshot.session_id);
    };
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
                turn_count: s?.turn_log_count ?? s?.turn_count ?? 0,
            });
            if (out.length >= 24) break;
        }
        return out;
    }, [savedSessions]);

    const emptyWorldSlot = (
        <HomeCardButton
            type="button"
            className="et-home-card et-home-card--world et-home-card--empty"
            onClick={() => onStudioForgeWorld?.()}
        >
            <span className="et-home-card__empty-icon" aria-hidden>
                +
            </span>
            <span className="et-home-card__empty-label">New world</span>
        </HomeCardButton>
    );

    const emptyPersonaSlot = (
        <HomeCardButton
            type="button"
            className="et-home-card et-home-card--persona et-home-card--empty"
            onClick={() => onStudioForgeCharacter?.()}
        >
            <span className="et-home-card__empty-icon" aria-hidden>
                +
            </span>
            <span className="et-home-card__empty-label">Add character</span>
        </HomeCardButton>
    );

    return (
        <div className="setup-wrap et-home-wrap">
            <div className="et-home-root">
                {degradedHealthMessage ? (
                    <div className="setup-health-banner" role="status">
                        {degradedHealthMessage}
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
                        Backend unreachable — demo roster only. Start the API to use your worlds.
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

                {resumeSnapshot ? (
                    <section className="et-home-shelf" aria-labelledby="et-shelf-latest">
                        <div className="et-home-shelf__head">
                            <h2 id="et-shelf-latest" className="et-home-shelf__title">
                                Latest chat
                            </h2>
                        </div>
                        <div className="et-home-shelf__strip">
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
                                            {resumeSnapshot.user_character?.substring(0, 2).toUpperCase() || '?'}
                                        </div>
                                    )}
                                </div>
                                <div className="et-home-card__info">
                                    <span className="et-home-card__title">{resumeSnapshot.title}</span>
                                    <span className="et-home-card__meta">
                                        {resumeSnapshot.world || 'standalone'} · {resumeSnapshot.turn_count} turns
                                    </span>
                                </div>
                            </HomeCardButton>
                        </div>
                    </section>
                ) : (
                    <header className="et-home-deck">
                        <div className="et-home-deck__cta">
                            <h1 className="et-home-deck__title et-home-deck__title--sm">Welcome back</h1>
                            <p className="et-home-deck__cta-text">
                                Your recent sessions and worlds are ready when you are.
                            </p>
                        </div>
                    </header>
                )}

                {recentChats.length ? (
                    <section className="et-home-shelf" aria-labelledby="et-shelf-recent">
                        <div className="et-home-shelf__head">
                            <h2 id="et-shelf-recent" className="et-home-shelf__title">
                                Recent chats
                            </h2>
                        </div>
                        <SpringScrollList axis="x" className="et-home-shelf__rail et-home-shelf__rail--spring">
                            <div className="et-home-shelf__strip">
                                {recentChats.map((chat) => {
                                    const match = (catalog.personas || []).find((p) => {
                                        if (String(p.world_id || '').toLowerCase() !== chat.world.toLowerCase()) return false;
                                        const key = String(p.char_key || '').toLowerCase();
                                        const nm = String(p.name || '').toLowerCase();
                                        const u = chat.user_character.toLowerCase();
                                        return u === key || u === nm || (nm && (u.includes(nm) || nm.includes(u)));
                                    });
                                    const portrait = match ? portraitUrl(match.world_id, match.char_key, apiBase) : '';
                                    return (
                                        <HomeCardButton
                                            key={chat.session_id}
                                            type="button"
                                            className="et-home-card et-home-card--recent"
                                            onClick={() => loadSession(chat.session_id)}
                                        >
                                            <div className="et-home-card__body">
                                                {portrait ? (
                                                    <div className="et-home-card__img" style={{ backgroundImage: `url(${portrait})` }} />
                                                ) : (
                                                    <div className="et-home-card__monogram">
                                                        {chat.user_character?.substring(0, 2).toUpperCase() || '?'}
                                                    </div>
                                                )}
                                            </div>
                                            <div className="et-home-card__info">
                                                <span className="et-home-card__title">{chat.title}</span>
                                                <span className="et-home-card__meta">
                                                    {chat.world || 'standalone'} · {chat.turn_count} turns
                                                </span>
                                            </div>
                                        </HomeCardButton>
                                    );
                                })}
                            </div>
                        </SpringScrollList>
                    </section>
                ) : null}

                <section className="et-home-shelf" aria-labelledby="et-shelf-worlds">
                    <div className="et-home-shelf__head">
                        <h2 id="et-shelf-worlds" className="et-home-shelf__title">
                            Worlds
                        </h2>
                    </div>
                    <SpringScrollList axis="x" className="et-home-shelf__rail et-home-shelf__rail--spring">
                        <div className="et-home-shelf__strip">
                            {sortedWorlds.length ? (
                                sortedWorlds.map((w) => {
                                    const cover = worldCoverUrl(w.cover_image, apiBase);
                                    const monogram = w.display_name?.substring(0, 1).toUpperCase() || '?';
                                    return (
                                        <HomeCardButton
                                            key={w.id}
                                            type="button"
                                            className="et-home-card et-home-card--world"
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
                                                    {w.technique_count ?? 0} techniques · {w.lore_entry_count ?? 0} lore
                                                </span>
                                            </div>
                                        </HomeCardButton>
                                    );
                                })
                            ) : (
                                emptyWorldSlot
                            )}
                        </div>
                    </SpringScrollList>
                </section>

                <section className="et-home-shelf" aria-labelledby="et-shelf-personas">
                    <div className="et-home-shelf__head">
                        <h2 id="et-shelf-personas" className="et-home-shelf__title">
                            Characters
                        </h2>
                        <div className="et-home-shelf__filters" role="tablist" aria-label="Character world filters">
                            <GhostButton
                                type="button"
                                className={`et-home-filter ${activePersonaWorld === 'all' ? 'et-home-filter--active' : ''}`}
                                onClick={() => setActivePersonaWorld('all')}
                            >
                                All ({sortedPersonas.length})
                            </GhostButton>
                            {personaWorldFilters.map((f) => (
                                <GhostButton
                                    key={f.id}
                                    type="button"
                                    className={`et-home-filter ${activePersonaWorld === f.id ? 'et-home-filter--active' : ''}`}
                                    onClick={() => setActivePersonaWorld(f.id)}
                                >
                                    {f.label} ({f.count})
                                </GhostButton>
                            ))}
                        </div>
                    </div>
                    <SpringScrollList
                        axis="x"
                        className="et-home-shelf__rail et-home-shelf__rail--tall et-home-shelf__rail--spring"
                    >
                        <div className="et-home-shelf__strip">
                            {visiblePersonas.length ? (
                                visiblePersonas.map((p) => {
                                    const portrait = portraitUrl(p.world_id, p.char_key, apiBase);
                                    const initials = p.name?.split(' ').map(n => n[0]).join('').substring(0, 2).toUpperCase() || '?';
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
                                                <span className="et-home-card__sub">{p.world_id}</span>
                                            </div>
                                        </HomeCardButton>
                                    );
                                })
                            ) : (
                                emptyPersonaSlot
                            )}
                        </div>
                    </SpringScrollList>
                </section>
            </div>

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
