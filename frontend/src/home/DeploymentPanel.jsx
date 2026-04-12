import { useEffect } from 'react';

function sessionMatchesPersona(meta, persona) {
    const u = (meta.user_character || '').trim().toLowerCase();
    if (!u) return false;
    const name = (persona.name || '').trim().toLowerCase();
    const k = (persona.char_key || '').trim().toLowerCase();
    return u === name || u === k || (name && (u.includes(name) || name.includes(u)));
}

function sessionsForWorld(sessions, worldId) {
    const w = (worldId || '').toLowerCase();
    return (sessions || []).filter((s) => (s.world || '').toLowerCase() === w).slice(0, 3);
}

function sessionsForPersona(sessions, persona) {
    return (sessions || []).filter((s) => sessionMatchesPersona(s, persona)).slice(0, 3);
}

function personaGalleryCard(p, onPick) {
    return (
        <button
            key={`${p.world_id}::${p.char_key}`}
            type="button"
            className="et-home-deploy-gallery-card"
            onClick={() => onPick(p)}
        >
            <span className="et-home-deploy-gallery-card__name">{p.name}</span>
            <span className="et-home-deploy-gallery-card__badge">{p.type_badge}</span>
        </button>
    );
}

function worldGalleryCard(w, onPick) {
    return (
        <button
            key={w.id}
            type="button"
            className="et-home-deploy-gallery-card et-home-deploy-gallery-card--world"
            onClick={() => onPick(w)}
        >
            <span className="et-home-deploy-gallery-card__name">{w.display_name}</span>
            <span className="et-home-deploy-gallery-card__meta">{w.id}</span>
        </button>
    );
}

export default function DeploymentPanel({
    mode,
    world,
    persona,
    catalog,
    savedSessions,
    onClose,
    onResumeSession,
    onLaunchInit,
    onEditWorld,
    onEditPersona,
}) {
    useEffect(() => {
        const onKey = (e) => {
            if (e.key === 'Escape') onClose();
        };
        window.addEventListener('keydown', onKey);
        return () => window.removeEventListener('keydown', onKey);
    }, [onClose]);

    const worlds = catalog?.worlds || [];
    const personas = catalog?.personas || [];

    const title =
        mode === 'world'
            ? world?.display_name || world?.id || 'World'
            : persona?.name || 'Character';

    const launchNewInWorld = (p) => {
        const uc = (p.char_key || p.name || '').trim().toLowerCase();
        onLaunchInit({
            world: world.id,
            user_character: uc,
            scene: 'Open scene',
            characters: [],
            skipRosterCheck: true,
            session_label: null,
        });
        onClose();
    };

    const launchPersonaInWorld = (w) => {
        const uc = (persona.char_key || persona.name || '').trim().toLowerCase();
        onLaunchInit({
            world: w.id,
            user_character: uc,
            scene: 'Open scene',
            characters: [],
            skipRosterCheck: true,
            session_label: null,
        });
        onClose();
    };

    const quickPersona = () => {
        const uc = (persona.char_key || persona.name || '').trim().toLowerCase();
        onLaunchInit({
            world: persona.world_id,
            user_character: uc,
            scene: 'Open scene',
            characters: [],
            skipRosterCheck: true,
            persona_only: true,
            session_label: null,
        });
        onClose();
    };

    const worldSessions = mode === 'world' ? sessionsForWorld(savedSessions, world?.id) : [];
    const personaSessions = mode === 'persona' ? sessionsForPersona(savedSessions, persona) : [];

    return (
        <div className="et-home-deploy-overlay" role="dialog" aria-modal="true" aria-labelledby="et-home-deploy-title">
            <button type="button" className="et-home-deploy-backdrop" aria-label="Close" onClick={onClose} />
            <div className="et-home-deploy-panel">
                <div className="et-home-deploy-head">
                    <h2 id="et-home-deploy-title" className="et-home-deploy-title">
                        {title}
                    </h2>
                    <button type="button" className="et-home-deploy-close" onClick={onClose} aria-label="Close">
                        ×
                    </button>
                </div>

                {mode === 'world' ? (
                    <div className="et-home-deploy-sections">
                        <section className="et-home-deploy-section">
                            <h3 className="et-home-deploy-section__label">Resume session</h3>
                            {worldSessions.length ? (
                                <ul className="et-home-deploy-list">
                                    {worldSessions.map((s) => (
                                        <li key={s.session_id}>
                                            <button
                                                type="button"
                                                className="et-home-deploy-row"
                                                onClick={() => {
                                                    onResumeSession(s.session_id);
                                                    onClose();
                                                }}
                                            >
                                                <span className="et-home-deploy-row__main">
                                                    {s.label || s.scene || 'Untitled'}
                                                </span>
                                                <span className="et-home-deploy-row__sub">
                                                    {s.user_character || '—'} · {s.turn_count ?? s.turn_log_count ?? 0} turns
                                                </span>
                                            </button>
                                        </li>
                                    ))}
                                </ul>
                            ) : (
                                <p className="et-home-deploy-empty">No saved runs in this world yet.</p>
                            )}
                        </section>

                        <section className="et-home-deploy-section">
                            <h3 className="et-home-deploy-section__label">New chronicle</h3>
                            <p className="et-home-deploy-hint">Pick a character to start a fresh session in this world.</p>
                            <div
                                className="et-home-deploy-gallery"
                                onWheel={(e) => {
                                    if (Math.abs(e.deltaY) < Math.abs(e.deltaX)) return;
                                    e.preventDefault();
                                    e.currentTarget.scrollLeft += e.deltaY;
                                }}
                            >
                                {personas.length ? (
                                    personas.map((p) => personaGalleryCard(p, launchNewInWorld))
                                ) : (
                                    <p className="et-home-deploy-empty">No characters across your worlds yet.</p>
                                )}
                            </div>
                        </section>

                        <button
                            type="button"
                            className="et-home-deploy-action"
                            onClick={() => {
                                onEditWorld(world.id);
                                onClose();
                            }}
                        >
                            Modify blueprint
                        </button>
                    </div>
                ) : (
                    <div className="et-home-deploy-sections">
                        <section className="et-home-deploy-section">
                            <h3 className="et-home-deploy-section__label">Resume session</h3>
                            {personaSessions.length ? (
                                <ul className="et-home-deploy-list">
                                    {personaSessions.map((s) => (
                                        <li key={s.session_id}>
                                            <button
                                                type="button"
                                                className="et-home-deploy-row"
                                                onClick={() => {
                                                    onResumeSession(s.session_id);
                                                    onClose();
                                                }}
                                            >
                                                <span className="et-home-deploy-row__main">
                                                    {s.label || s.scene || 'Untitled'}
                                                </span>
                                                <span className="et-home-deploy-row__sub">
                                                    {s.world || '—'} · {s.turn_count ?? s.turn_log_count ?? 0} turns
                                                </span>
                                            </button>
                                        </li>
                                    ))}
                                </ul>
                            ) : (
                                <p className="et-home-deploy-empty">No saved runs with this character yet.</p>
                            )}
                        </section>

                        <section className="et-home-deploy-section">
                            <h3 className="et-home-deploy-section__label">Quick interaction</h3>
                            <p className="et-home-deploy-hint">
                                One-on-one persona focus; world RAG and heavy rules are trimmed for a lighter run.
                            </p>
                            <button type="button" className="et-home-deploy-action" onClick={quickPersona}>
                                Start quick session
                            </button>
                        </section>

                        <section className="et-home-deploy-section">
                            <h3 className="et-home-deploy-section__label">Deploy to world</h3>
                            <div
                                className="et-home-deploy-gallery"
                                onWheel={(e) => {
                                    if (Math.abs(e.deltaY) < Math.abs(e.deltaX)) return;
                                    e.preventDefault();
                                    e.currentTarget.scrollLeft += e.deltaY;
                                }}
                            >
                                {worlds.length ? (
                                    worlds.map((w) => worldGalleryCard(w, launchPersonaInWorld))
                                ) : (
                                    <p className="et-home-deploy-empty">No worlds yet.</p>
                                )}
                            </div>
                        </section>

                        <button
                            type="button"
                            className="et-home-deploy-action"
                            onClick={() => {
                                onEditPersona(persona);
                                onClose();
                            }}
                        >
                            Modify persona
                        </button>
                    </div>
                )}
            </div>
        </div>
    );
}
