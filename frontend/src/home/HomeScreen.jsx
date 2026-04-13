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

export default function HomeScreen({
    apiBase,
    savedSessions,
    loadSession,
    launchFromHome,
    setSetupRoute,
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
    onStudioOpenSection,
    onStudioForgeWorld,
    onStudioForgeCharacter,
    onStudioForgePersona,
}) {
    const [catalog, setCatalog] = useState({ worlds: [], personas: [], resume: null });
    const [catalogError, setCatalogError] = useState('');
    const [deploy, setDeploy] = useState(null);
    const [mruTick, setMruTick] = useState(0);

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
        [catalog.worlds, mruW, mruTick],
    );
    const sortedPersonas = useMemo(
        () => sortPersonasByMru(catalog.personas, mruP),
        [catalog.personas, mruP, mruTick],
    );

    const openWorldDeploy = (w) => {
        bumpMru(LS_MRU_WORLDS, w.id);
        setMruTick((t) => t + 1);
        setDeploy({ mode: 'world', world: w });
    };

    const openPersonaDeploy = (p) => {
        bumpMru(LS_MRU_PERSONAS, `${p.world_id}::${p.char_key}`);
        setMruTick((t) => t + 1);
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

    const onResumeDeck = () => {
        if (!resumeSnapshot?.session_id) return;
        loadSession(resumeSnapshot.session_id);
    };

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
                            aria-label="Dismiss"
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

                <header
                    className={`et-home-deck ${resumeSnapshot ? '' : 'et-home-deck--collapsed'}`}
                    aria-label="Observation deck"
                >
                    {resumeSnapshot ? (
                        <>
                            <p className="et-home-deck__eyebrow">Most recent simulation</p>
                            <h1 className="et-home-deck__title">{resumeSnapshot.title}</h1>
                            <pre className="et-home-deck__readout" aria-label="World state readout">
                                {`DAY_COUNT=${resumeSnapshot.readout?.DAY_COUNT ?? '—'}
CURRENT_LOCATION=${resumeSnapshot.readout?.CURRENT_LOCATION ?? '—'}
VITALS_HP=${resumeSnapshot.readout?.VITALS_HP ?? '—'}
TURN_COUNT=${resumeSnapshot.readout?.TURN_COUNT ?? '—'}`}
                            </pre>
                            <PrimaryButton
                                type="button"
                                className="et-home-deck__resume setup-btn"
                                disabled={loading}
                                onClick={onResumeDeck}
                            >
                                Resume simulation
                            </PrimaryButton>
                        </>
                    ) : (
                        <div className="et-home-deck__cta">
                            <h1 className="et-home-deck__title et-home-deck__title--sm">New project</h1>
                            <p className="et-home-deck__cta-text">
                                No saved sessions yet. Create a world and cast, or start a structured new run.
                            </p>
                            <div className="et-home-deck__cta-row">
                                <PrimaryButton type="button" className="setup-btn" onClick={() => onStudioOpenSection?.('worlds')}>
                                    Studio · worlds &amp; cast
                                </PrimaryButton>
                                <GhostButton type="button" className="et-home-deck__ghost" onClick={() => setSetupRoute('new-run')}>
                                    New run
                                </GhostButton>
                            </div>
                        </div>
                    )}
                </header>

                <div className="et-home-toolbar">
                    <GhostButton type="button" className="et-home-toolbar__link" onClick={() => setSetupRoute('sessions')}>
                        Saved sessions
                    </GhostButton>
                    <GhostButton type="button" className="et-home-toolbar__link" onClick={() => setSetupRoute('new-run')}>
                        New run
                    </GhostButton>
                    <GhostButton type="button" className="et-home-toolbar__link" onClick={() => onStudioOpenSection?.('worlds')}>
                        Studio
                    </GhostButton>
                    <GhostButton
                        type="button"
                        className="et-home-toolbar__link et-home-toolbar__link--muted"
                        onClick={() => setSetupRoute('worlds')}
                    >
                        Legacy roster
                    </GhostButton>
                    <GhostButton
                        type="button"
                        className="et-home-toolbar__link et-home-toolbar__link--muted"
                        onClick={() => setSetupRoute('hub')}
                    >
                        Classic hub
                    </GhostButton>
                </div>

                <section className="et-home-shelf" aria-labelledby="et-shelf-worlds">
                    <div className="et-home-shelf__head">
                        <h2 id="et-shelf-worlds" className="et-home-shelf__title">
                            World blueprints
                        </h2>
                        <span className="et-home-shelf__hint">Scroll horizontally · click for resume, new run, or Studio</span>
                    </div>
                    <SpringScrollList axis="x" className="et-home-shelf__rail et-home-shelf__rail--spring">
                        <div className="et-home-shelf__strip">
                            {sortedWorlds.length ? (
                                sortedWorlds.map((w) => (
                                    <HomeCardButton
                                        key={w.id}
                                        type="button"
                                        className="et-home-card et-home-card--world"
                                        onClick={() => openWorldDeploy(w)}
                                    >
                                        <span className="et-home-card__title">{w.display_name}</span>
                                        <span className="et-home-card__meta">
                                            Techniques {w.technique_count ?? 0} · Lore {w.lore_entry_count ?? 0} · Entities{' '}
                                            {w.entity_count ?? 0}
                                        </span>
                                    </HomeCardButton>
                                ))
                            ) : (
                                emptyWorldSlot
                            )}
                        </div>
                    </SpringScrollList>
                </section>

                <section className="et-home-shelf" aria-labelledby="et-shelf-personas">
                    <div className="et-home-shelf__head">
                        <h2 id="et-shelf-personas" className="et-home-shelf__title">
                            Persona blueprints
                        </h2>
                        <span className="et-home-shelf__hint">Scroll horizontally · click for quick session, deploy, or Studio</span>
                    </div>
                    <SpringScrollList
                        axis="x"
                        className="et-home-shelf__rail et-home-shelf__rail--tall et-home-shelf__rail--spring"
                    >
                        <div className="et-home-shelf__strip">
                            {sortedPersonas.length ? (
                                sortedPersonas.map((p) => (
                                    <HomeCardButton
                                        key={`${p.world_id}::${p.char_key}`}
                                        type="button"
                                        className="et-home-card et-home-card--persona"
                                        onClick={() => openPersonaDeploy(p)}
                                    >
                                        <span className="et-home-persona-badge">{p.type_badge}</span>
                                        <span className="et-home-card__title">{p.name}</span>
                                        <span className="et-home-card__sub">{p.world_id}</span>
                                    </HomeCardButton>
                                ))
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
