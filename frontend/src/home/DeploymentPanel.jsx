import { useEffect, useMemo, useState } from 'react';
import GhostButton from '../components/ui/GhostButton';
import HomeCardButton from '../components/ui/HomeCardButton';
import PrimaryButton from '../components/ui/PrimaryButton';

function scoreCharacterMru(savedSessions, worldId, charKey, charName) {
    const targetWorld = String(worldId || '').toLowerCase();
    const key = String(charKey || '').toLowerCase();
    const name = String(charName || '').toLowerCase();
    let score = 0;
    (savedSessions || []).forEach((s, idx) => {
        if (String(s.world || '').toLowerCase() !== targetWorld) return;
        const u = String(s.user_character || '').toLowerCase();
        if (!u) return;
        const matches = u === key || u === name || (name && (u.includes(name) || name.includes(u)));
        if (matches) score += Math.max(1, 1000 - idx);
    });
    return score;
}

function portraitUrlFor(entry) {
    const worldId = String(entry?.world_id || '').trim();
    const charKey = String(entry?.char_key || entry?.char_id || '').trim();
    if (!worldId || !charKey) return '';
    return `/api/studio/portrait?world_id=${encodeURIComponent(worldId)}&char_id=${encodeURIComponent(charKey)}`;
}

function charLabel(entry) {
    return String(entry?.name || entry?.char_key || entry?.char_id || '').trim();
}

export default function DeploymentPanel({
    apiBase,
    mode,
    world,
    persona,
    catalog,
    savedSessions,
    onClose,
    onLaunchInit,
    onEditWorld,
    onCreatePersona,
}) {
    const [step, setStep] = useState(1);
    const [pcQuery, setPcQuery] = useState('');
    const [npcQuery, setNpcQuery] = useState('');
    const [selectedPc, setSelectedPc] = useState(null);
    const [selectedNpcs, setSelectedNpcs] = useState([]);

    const [selectedWorldId, setSelectedWorldId] = useState('standalone');
    const [personaQuery, setPersonaQuery] = useState('');
    const [selectedPersonaId, setSelectedPersonaId] = useState(null);
    const [personaOptions, setPersonaOptions] = useState([]);
    const [usePersonaInWorld, setUsePersonaInWorld] = useState(false);

    useEffect(() => {
        const onKey = (e) => {
            if (e.key === 'Escape') onClose();
        };
        window.addEventListener('keydown', onKey);
        return () => window.removeEventListener('keydown', onKey);
    }, [onClose]);

    useEffect(() => {
        setStep(1);
        setPcQuery('');
        setNpcQuery('');
        setPersonaQuery('');
        setSelectedPc(null);
        setSelectedNpcs([]);
        setSelectedWorldId('standalone');
        setSelectedPersonaId(null);
        setUsePersonaInWorld(false);
    }, [mode, world?.id, persona?.char_key, persona?.world_id]);

    useEffect(() => {
        if (mode !== 'persona' && mode !== 'world') return;
        let cancelled = false;
        (async () => {
            try {
                const base = String(apiBase || '').replace(/\/$/, '');
                const r = await fetch(`${base}/api/studio/personas`);
                if (!r.ok) return;
                const rows = await r.json();
                if (!cancelled) setPersonaOptions(Array.isArray(rows) ? rows : []);
            } catch {
                if (!cancelled) setPersonaOptions([]);
            }
        })();
        return () => {
            cancelled = true;
        };
    }, [mode, apiBase]);

    const allCharsInWorld = useMemo(() => {
        const rows = catalog?.personas || [];
        const worldId = String(world?.id || '').toLowerCase();
        return rows
            .filter((r) => String(r.world_id || '').toLowerCase() === worldId)
            .map((r) => ({
                ...r,
                mruScore: scoreCharacterMru(savedSessions, worldId, r.char_key, r.name),
            }))
            .sort((a, b) => {
                if (b.mruScore !== a.mruScore) return b.mruScore - a.mruScore;
                return charLabel(a).localeCompare(charLabel(b));
            });
    }, [catalog?.personas, world?.id, savedSessions]);

    const filteredPc = useMemo(() => {
        const q = pcQuery.trim().toLowerCase();
        if (!q) return allCharsInWorld;
        return allCharsInWorld.filter((c) => charLabel(c).toLowerCase().includes(q));
    }, [allCharsInWorld, pcQuery]);

    const filteredNpc = useMemo(() => {
        const q = npcQuery.trim().toLowerCase();
        return allCharsInWorld.filter((c) => {
            if (selectedPc && c.char_key === selectedPc.char_key) return false;
            if (!q) return true;
            return charLabel(c).toLowerCase().includes(q);
        });
    }, [allCharsInWorld, npcQuery, selectedPc]);

    const worlds = catalog?.worlds || [];
    const selectedWorld = selectedWorldId === 'standalone' ? null : worlds.find((w) => w.id === selectedWorldId) || null;

    const filteredPersonas = useMemo(() => {
        const q = personaQuery.trim().toLowerCase();
        return (personaOptions || []).filter((p) => {
            const nm = String(p.name || '').toLowerCase();
            return !q || nm.includes(q);
        });
    }, [personaOptions, personaQuery]);

    const selectedPersona = useMemo(
        () => (personaOptions || []).find((p) => String(p.char_id) === String(selectedPersonaId)) || null,
        [personaOptions, selectedPersonaId],
    );

    const worldSummary =
        selectedPc && selectedNpcs.length > 0
            ? `Playing as ${selectedPc.name} · ${selectedNpcs.length} NPCs · ${world?.display_name || world?.id || ''}`
            : selectedPc
              ? `Playing as ${selectedPc.name} · solo`
              : `Choose your PC`;

    const personaSummary = `${charLabel(persona)} · ${selectedWorld ? selectedWorld.display_name : 'Standalone'} · ${selectedPersona ? selectedPersona.name : 'No persona'}`;

    const startWorldSession = () => {
        if (!selectedPc) return;
        onLaunchInit({
            world: String(world?.id || '').toLowerCase(),
            user_character: String(selectedPc.char_key || selectedPc.name || '').toLowerCase(),
            characters: selectedNpcs.map((c) => String(c.char_key || c.name || '').toLowerCase()),
            persona_id: usePersonaInWorld && selectedPersona ? String(selectedPersona.char_id || '') : null,
            scene: 'Open scene',
            skipRosterCheck: true,
        });
        onClose();
    };

    const startCharacterSession = () => {
        const worldId = selectedWorld ? String(selectedWorld.id || '').toLowerCase() : 'standalone';
        onLaunchInit({
            world: worldId,
            standalone: worldId === 'standalone',
            user_character: String(persona?.char_key || persona?.name || '').toLowerCase(),
            characters: [],
            persona_id: selectedPersona ? String(selectedPersona.char_id || '') : null,
            scene: 'Open scene',
            skipRosterCheck: true,
        });
        onClose();
    };

    return (
        <div className="et-home-deploy-overlay" role="dialog" aria-modal="true" aria-labelledby="et-home-deploy-title">
            <GhostButton type="button" className="et-home-deploy-backdrop" aria-label="Close" onClick={onClose} />
            <div className={`et-home-deploy-panel et-home-deploy-panel--${mode}`}>
                <div className="et-home-deploy-head">
                    <h2 id="et-home-deploy-title" className="et-home-deploy-title">
                        {mode === 'world' ? world?.display_name || world?.id || 'World' : charLabel(persona)}
                    </h2>
                    <span className="et-home-deploy-step">{step} / 2</span>
                    <GhostButton type="button" className="et-home-deploy-close" onClick={onClose} aria-label="Close">
                        ×
                    </GhostButton>
                </div>

                {mode === 'world' ? (
                    <div className="et-home-deploy-sections">
                        {step === 1 ? (
                            <section className="et-home-deploy-section">
                                <h3 className="et-home-deploy-section__label">Step 1 — Select PC</h3>
                                <input
                                    type="text"
                                    className="et-home-deploy-search"
                                    placeholder="Search character..."
                                    value={pcQuery}
                                    onChange={(e) => setPcQuery(e.target.value)}
                                />
                                <div className="et-home-deploy-grid-scroll">
                                    <div className="et-home-deploy-grid">
                                        {filteredPc.map((c) => {
                                            const active = selectedPc?.char_key === c.char_key;
                                            return (
                                                <HomeCardButton
                                                    key={`${c.world_id}:${c.char_key}`}
                                                    type="button"
                                                    className={`et-home-card et-home-card--persona et-home-deploy-pc-card ${active ? 'is-selected' : ''}`}
                                                    onMouseDown={(e) => e.preventDefault()}
                                                    onClick={() => {
                                                        setSelectedPc(c);
                                                        setSelectedNpcs((prev) => prev.filter((n) => n.char_key !== c.char_key));
                                                    }}
                                                >
                                                    {active ? <span className="et-home-deploy-chip">PC</span> : null}
                                                    <span className="et-home-card__title">{c.name}</span>
                                                    <span className="et-home-card__sub">{c.char_key}</span>
                                                </HomeCardButton>
                                            );
                                        })}
                                    </div>
                                </div>
                                <div className="et-home-deploy-summary">{worldSummary}</div>
                                <div className="et-home-deploy-persona-opt">
                                    <GhostButton
                                        type="button"
                                        className={`et-home-deploy-persona-toggle ${usePersonaInWorld ? 'active' : ''}`}
                                        onClick={() => {
                                            const next = !usePersonaInWorld;
                                            setUsePersonaInWorld(next);
                                            if (next && !selectedPersonaId && personaOptions[0]?.char_id) {
                                                setSelectedPersonaId(String(personaOptions[0].char_id));
                                            }
                                        }}
                                    >
                                        {usePersonaInWorld ? 'Persona enabled' : 'Use my persona'}
                                    </GhostButton>
                                    <p className="et-home-deploy-persona-hint">
                                        Optional memory profile for stronger voice and identity continuity.
                                    </p>
                                    {usePersonaInWorld ? (
                                        personaOptions.length ? (
                                            <select
                                                className="et-home-deploy-persona-select"
                                                value={selectedPersonaId || ''}
                                                onChange={(e) => setSelectedPersonaId(e.target.value || null)}
                                            >
                                                <option value="">No persona</option>
                                                {personaOptions.map((p) => (
                                                    <option key={`${p.world_id}:${p.char_id}`} value={String(p.char_id || '')}>
                                                        {p.name}
                                                    </option>
                                                ))}
                                            </select>
                                        ) : (
                                            <GhostButton
                                                type="button"
                                                className="et-home-deploy-studio-link"
                                                onClick={() => {
                                                    onCreatePersona?.();
                                                    onClose();
                                                }}
                                            >
                                                No personas yet. Create one in Studio →
                                            </GhostButton>
                                        )
                                    ) : null}
                                </div>
                                <div className="et-home-deploy-actions">
                                    <GhostButton type="button" onClick={onClose}>
                                        Cancel
                                    </GhostButton>
                                    <PrimaryButton type="button" disabled={!selectedPc} onClick={() => setStep(2)}>
                                        Next
                                    </PrimaryButton>
                                </div>
                            </section>
                        ) : (
                            <section className="et-home-deploy-section">
                                <h3 className="et-home-deploy-section__label">Step 2 — Select NPCs</h3>
                                <input
                                    type="text"
                                    className="et-home-deploy-search"
                                    placeholder="Search NPC..."
                                    value={npcQuery}
                                    onChange={(e) => setNpcQuery(e.target.value)}
                                />
                                <div className="et-home-deploy-list-scroll">
                                    <div className="et-home-deploy-npc-list">
                                        {filteredNpc.map((c) => {
                                            const active = selectedNpcs.some((n) => n.char_key === c.char_key);
                                            return (
                                                <GhostButton
                                                    key={`${c.world_id}:${c.char_key}`}
                                                    type="button"
                                                    className={`et-home-deploy-npc-row ${active ? 'is-selected' : ''}`}
                                                    onMouseDown={(e) => e.preventDefault()}
                                                    onClick={() =>
                                                        setSelectedNpcs((prev) =>
                                                            prev.some((n) => n.char_key === c.char_key)
                                                                ? prev.filter((n) => n.char_key !== c.char_key)
                                                                : [...prev, c],
                                                        )
                                                    }
                                                >
                                                    <span className="et-home-deploy-avatar-wrap">
                                                        <img
                                                            src={portraitUrlFor(c)}
                                                            alt=""
                                                            className="et-home-deploy-avatar"
                                                            onError={(e) => {
                                                                e.currentTarget.style.display = 'none';
                                                            }}
                                                        />
                                                    </span>
                                                    <span className="et-home-deploy-npc-name">{c.name}</span>
                                                    <span className={`et-home-deploy-check ${active ? 'is-on' : ''}`} />
                                                </GhostButton>
                                            );
                                        })}
                                    </div>
                                </div>
                                <div className="et-home-deploy-summary">{worldSummary}</div>
                                <div className="et-home-deploy-actions">
                                    <GhostButton type="button" onClick={() => setStep(1)}>
                                        Back
                                    </GhostButton>
                                    <PrimaryButton type="button" onClick={startWorldSession}>
                                        Start session
                                    </PrimaryButton>
                                </div>
                                <GhostButton
                                    type="button"
                                    className="et-home-deploy-studio-link"
                                    onClick={() => {
                                        onEditWorld?.(world?.id);
                                        onClose();
                                    }}
                                >
                                    Edit this world in Studio →
                                </GhostButton>
                            </section>
                        )}
                    </div>
                ) : (
                    <div className="et-home-deploy-sections">
                        {step === 1 ? (
                            <section className="et-home-deploy-section">
                                <h3 className="et-home-deploy-section__label">Step 1 — Select world</h3>
                                <div className="et-home-deploy-worlds-scroll">
                                    <div className="et-home-deploy-worlds-row">
                                        <HomeCardButton
                                            type="button"
                                            className={`et-home-card et-home-card--world et-home-deploy-world-card et-home-deploy-world-card--standalone ${selectedWorldId === 'standalone' ? 'is-selected' : ''}`}
                                            onMouseDown={(e) => e.preventDefault()}
                                            onClick={() => setSelectedWorldId('standalone')}
                                        >
                                            <span className="et-home-card__title">Start fresh</span>
                                            <span className="et-home-card__meta">World builds itself from conversation</span>
                                        </HomeCardButton>
                                        {worlds.map((w) => (
                                            <HomeCardButton
                                                key={w.id}
                                                type="button"
                                                className={`et-home-card et-home-card--world et-home-deploy-world-card ${selectedWorldId === w.id ? 'is-selected' : ''}`}
                                                onMouseDown={(e) => e.preventDefault()}
                                                onClick={() =>
                                                    setSelectedWorldId((prev) => (prev === w.id ? 'standalone' : w.id))
                                                }
                                            >
                                                <span className="et-home-card__title">{w.display_name}</span>
                                                <span className="et-home-card__meta">{w.entity_count || 0} characters</span>
                                            </HomeCardButton>
                                        ))}
                                    </div>
                                </div>
                                <div className="et-home-deploy-summary">{personaSummary}</div>
                                <div className="et-home-deploy-actions">
                                    <GhostButton type="button" onClick={onClose}>
                                        Cancel
                                    </GhostButton>
                                    <PrimaryButton type="button" onClick={() => setStep(2)}>
                                        Next
                                    </PrimaryButton>
                                </div>
                            </section>
                        ) : (
                            <section className="et-home-deploy-section">
                                <h3 className="et-home-deploy-section__label">Step 2 — Select persona (optional)</h3>
                                {personaOptions.length ? (
                                    <>
                                        <input
                                            type="text"
                                            className="et-home-deploy-search"
                                            placeholder="Search persona..."
                                            value={personaQuery}
                                            onChange={(e) => setPersonaQuery(e.target.value)}
                                        />
                                        <div className="et-home-deploy-grid-scroll">
                                            <div className="et-home-deploy-grid">
                                                {filteredPersonas.map((p) => {
                                                    const active = String(selectedPersonaId || '') === String(p.char_id || '');
                                                    return (
                                                        <HomeCardButton
                                                            key={`${p.world_id}:${p.char_id}`}
                                                            type="button"
                                                            className={`et-home-card et-home-card--persona et-home-deploy-pc-card ${active ? 'is-selected' : ''}`}
                                                            onMouseDown={(e) => e.preventDefault()}
                                                            onClick={() =>
                                                                setSelectedPersonaId((prev) =>
                                                                    String(prev || '') === String(p.char_id || '')
                                                                        ? null
                                                                        : String(p.char_id || ''),
                                                                )
                                                            }
                                                        >
                                                            {active ? <span className="et-home-deploy-chip">YOU</span> : null}
                                                            <span className="et-home-card__title">{p.name}</span>
                                                            <span className="et-home-card__sub">{p.char_id}</span>
                                                        </HomeCardButton>
                                                    );
                                                })}
                                            </div>
                                        </div>
                                    </>
                                ) : (
                                    <div className="et-home-deploy-empty-state">
                                        <p>No personas yet. Create one in Studio.</p>
                                        <GhostButton
                                            type="button"
                                            className="et-home-deploy-studio-link"
                                            onClick={() => {
                                                onCreatePersona?.();
                                                onClose();
                                            }}
                                        >
                                            Create persona in Studio →
                                        </GhostButton>
                                    </div>
                                )}
                                <div className="et-home-deploy-summary">{personaSummary}</div>
                                <div className="et-home-deploy-actions">
                                    <GhostButton type="button" onClick={() => setStep(1)}>
                                        Back
                                    </GhostButton>
                                    <PrimaryButton type="button" onClick={startCharacterSession}>
                                        Start session
                                    </PrimaryButton>
                                </div>
                            </section>
                        )}
                    </div>
                )}
            </div>
        </div>
    );
}
