import './home.css';
import { useEffect, useMemo, useState } from 'react';
import GhostButton from '../components/ui/GhostButton';
import CustomSelect from '../components/ui/CustomSelect';
import HomeCardButton from '../components/ui/HomeCardButton';
import PrimaryButton from '../components/ui/PrimaryButton';
import { Icons } from '../components/ui/Icons';
import LibraryRulesSection from '../components/library/LibraryRulesSection';
import { resolvePortraitUrl } from '../utils/portraitUrl';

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

function portraitUrlFor(entry, apiBase, worldId) {
    return resolvePortraitUrl(entry?.portrait, apiBase, worldId || entry?.world_id || '');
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
    onCreatePersona,
}) {
    const [step, setStep] = useState(1);
    const [pcQuery, setPcQuery] = useState('');
    const [npcQuery, setNpcQuery] = useState('');
    const [selectedPc, setSelectedPc] = useState(null);
    const [selectedNpcs, setSelectedNpcs] = useState([]);

    const [personaQuery, setPersonaQuery] = useState('');
    const [selectedPersonaId, setSelectedPersonaId] = useState(null);
    const [playerName, setPlayerName] = useState('');
    const [personaOptions, setPersonaOptions] = useState([]);
    const [usePersonaInWorld, setUsePersonaInWorld] = useState(false);
    const [scene, setScene] = useState('Open scene');
    const [systems, setSystems] = useState({
        inventory: true,
        techniques: true,
        npc_intent: true,
        rules_validation: true,
        analyst: true,
        memory: true,
        referenced_entities: true,
        referenced_entities_semantic: true,
    });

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
        setSelectedPersonaId(null);
        setPlayerName('');
        setUsePersonaInWorld(false);
        setScene('Open scene');
        setSystems(
            mode === 'persona'
                ? {
                    inventory: false,
                    techniques: false,
                    npc_intent: true,
                    rules_validation: false,
                    analyst: true,
                    memory: true,
                    referenced_entities: false,
                    referenced_entities_semantic: false,
                }
                : {
                    inventory: true,
                    techniques: true,
                    npc_intent: true,
                    rules_validation: true,
                    analyst: true,
                    memory: true,
                    referenced_entities: true,
                    referenced_entities_semantic: true,
                },
        );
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

    useEffect(() => {
        if (mode !== 'world' || step !== 1) return;
        if (allCharsInWorld.length === 1 && !selectedPc) {
            setSelectedPc(allCharsInWorld[0]);
        }
    }, [mode, step, allCharsInWorld, selectedPc]);

    const filteredNpc = useMemo(() => {
        const q = npcQuery.trim().toLowerCase();
        return allCharsInWorld.filter((c) => {
            if (String(c.type || '').toLowerCase() === 'persona') return false;
            if (selectedPc && c.char_key === selectedPc.char_key) return false;
            if (!q) return true;
            return charLabel(c).toLowerCase().includes(q);
        });
    }, [allCharsInWorld, npcQuery, selectedPc]);

    const worlds = catalog?.worlds || [];
    const characterDmSourceWorldId = useMemo(() => {
        const wid = String(persona?.world_id || '').trim().toLowerCase();
        return wid || 'standalone';
    }, [persona?.world_id]);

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

    const trimmedPlayerName = String(playerName || '').trim();
    const hasPlayerName = trimmedPlayerName.length > 0;

    useEffect(() => {
        if (mode !== 'persona') return;
        const nm = String(selectedPersona?.name || '').trim();
        if (nm) setPlayerName(nm);
    }, [mode, selectedPersona?.char_id, selectedPersona?.name]);

    const startWorldSession = () => {
        if (!selectedPc) return;
        const pcKey = String(selectedPc.char_key || selectedPc.name || '').toLowerCase();
        const npcKeys = selectedNpcs.map((c) => String(c.char_key || c.name || '').toLowerCase());
        onLaunchInit({
            world: String(world?.id || '').toLowerCase(),
            user_character: pcKey,
            characters: [...new Set([pcKey, ...npcKeys].filter(Boolean))],
            persona_id: usePersonaInWorld && selectedPersona ? String(selectedPersona.char_id || '') : null,
            scene: scene.trim() || 'Open scene',
            use_inventory: Boolean(systems.inventory),
            systems,
            skipRosterCheck: true,
        });
        onClose();
    };

    const startCharacterSession = () => {
        const sourceWorldId = characterDmSourceWorldId;
        const sourceTargetKey = String(persona?.char_key || persona?.char_id || persona?.name || '')
            .trim()
            .toLowerCase();
        const selectedPersonaKey = String(selectedPersona?.char_id || '').trim().toLowerCase();
        const targetKey = sourceTargetKey;
        if (!targetKey || !hasPlayerName) return;
        const playerKey = selectedPersonaKey || 'you';
        onLaunchInit({
            world: sourceWorldId,
            user_character: playerKey,
            user_character_label: trimmedPlayerName,
            characters: [],
            persona_id: selectedPersonaKey || null,
            chat_mode: 'character_dm',
            target_character_id: targetKey,
            target_world_id: sourceWorldId,
            scene: scene.trim() || 'Open scene',
            use_inventory: Boolean(systems.inventory),
            systems,
            skipRosterCheck: true,
        });
        onClose();
    };

    const toggleSystem = (key) => {
        setSystems((prev) => ({ ...prev, [key]: !prev[key] }));
    };

    const renderSystemsAndRules = (scope, scopeKey) => (
        <>
            <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '0.45rem', marginTop: '0.4rem' }}>
                <label><input type="checkbox" checked={!!systems.inventory} onChange={() => toggleSystem('inventory')} /> Inventory</label>
                <label><input type="checkbox" checked={!!systems.techniques} onChange={() => toggleSystem('techniques')} /> Techniques</label>
                <label><input type="checkbox" checked={!!systems.npc_intent} onChange={() => toggleSystem('npc_intent')} /> NPC intent</label>
                <label><input type="checkbox" checked={!!systems.rules_validation} onChange={() => toggleSystem('rules_validation')} /> Rules validation</label>
                <label><input type="checkbox" checked={!!systems.analyst} onChange={() => toggleSystem('analyst')} /> Analyst</label>
                <label><input type="checkbox" checked={!!systems.memory} onChange={() => toggleSystem('memory')} /> Memory</label>
                <label><input type="checkbox" checked={!!systems.referenced_entities} onChange={() => toggleSystem('referenced_entities')} /> Referenced entities</label>
                <label><input type="checkbox" checked={!!systems.referenced_entities_semantic} onChange={() => toggleSystem('referenced_entities_semantic')} disabled={!systems.referenced_entities} /> Semantic refs</label>
            </div>
            <div className="et-home-deploy-rules">
                <LibraryRulesSection
                    apiBase={apiBase}
                    title={scope === 'world' ? 'RULES (world)' : 'RULES (character)'}
                    scope={scope}
                    scopeKey={scopeKey}
                />
            </div>
        </>
    );

    return (
        <div className="et-home-deploy-overlay" role="dialog" aria-modal="true">
            <button
                type="button"
                className="et-home-deploy-backdrop"
                onClick={onClose}
                aria-label="Close"
            />
            <div className={`et-home-deploy-panel et-home-deploy-panel--${mode}`}>
                <div className="et-home-deploy-head">
                    <h2 className="et-home-deploy-title">
                        {mode === 'world' ? world?.display_name || world?.id || 'World' : charLabel(persona)}
                    </h2>
                    <span className="et-home-deploy-step">{`${step} / 3`}</span>
                    <GhostButton
                        type="button"
                        className="et-home-deploy-close et-icon-action"
                        onClick={onClose}
                        title="Close"
                        aria-label="Close deployment panel"
                    >
                        <Icons.X aria-hidden />
                    </GhostButton>
                </div>

                {mode === 'world' ? (
                    <div className="et-home-deploy-sections">
                        {step === 1 ? (
                            <section className="et-home-deploy-section">
                                <h3 className="et-home-deploy-section__label">Step 1: Cast</h3>
                                <h4 className="et-home-deploy-subhead">Choose your character</h4>
                                <input
                                    type="text"
                                    className="et-home-deploy-search"
                                    placeholder="Search characters…"
                                    value={pcQuery}
                                    onChange={(e) => setPcQuery(e.target.value)}
                                />
                                <div className="et-home-deploy-list-scroll et-home-deploy-list-scroll--pc">
                                    <div className="et-home-deploy-npc-list">
                                        {filteredPc.map((c) => {
                                            const active = selectedPc?.char_key === c.char_key;
                                            const avSrc = portraitUrlFor(c, apiBase, world?.id);
                                            const avInitials = String(c.name || c.char_key || '?')
                                                .split(/\s+/)
                                                .map((x) => x[0])
                                                .join('')
                                                .slice(0, 2)
                                                .toUpperCase();
                                            return (
                                                <GhostButton
                                                    key={`${c.world_id}:${c.char_key}`}
                                                    type="button"
                                                    className={`et-home-deploy-npc-row ${active ? 'is-selected' : ''}`}
                                                    onMouseDown={(e) => e.preventDefault()}
                                                    onClick={() => {
                                                        setSelectedPc(c);
                                                        setSelectedNpcs((prev) => prev.filter((n) => n.char_key !== c.char_key));
                                                    }}
                                                >
                                                    <span className="et-home-deploy-avatar-wrap">
                                                        {avSrc ? (
                                                            <img src={avSrc} alt="" className="et-home-deploy-avatar" onError={(e) => { e.currentTarget.style.display = 'none'; }} />
                                                        ) : (
                                                            <span className="et-home-deploy-avatar et-home-deploy-avatar--mono" aria-hidden>{avInitials}</span>
                                                        )}
                                                    </span>
                                                    <span className="et-home-deploy-npc-name">{c.name}</span>
                                                    <span className={`et-home-deploy-check ${active ? 'is-on' : ''}`} />
                                                </GhostButton>
                                            );
                                        })}
                                    </div>
                                </div>
                                <h4 className="et-home-deploy-subhead et-home-deploy-subhead--npcs">Choose NPCs in scene</h4>
                                <input
                                    type="text"
                                    className="et-home-deploy-search"
                                    placeholder="Search NPCs…"
                                    value={npcQuery}
                                    onChange={(e) => setNpcQuery(e.target.value)}
                                />
                                <div className="et-home-deploy-list-scroll et-home-deploy-list-scroll--npc">
                                    <div className="et-home-deploy-npc-list">
                                        {filteredNpc.map((c) => {
                                            const active = selectedNpcs.some((n) => n.char_key === c.char_key);
                                            const avSrc = portraitUrlFor(c, apiBase, world?.id);
                                            const avInitials = String(c.name || c.char_key || '?')
                                                .split(/\s+/)
                                                .map((x) => x[0])
                                                .join('')
                                                .slice(0, 2)
                                                .toUpperCase();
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
                                                        {avSrc ? (
                                                            <img src={avSrc} alt="" className="et-home-deploy-avatar" onError={(e) => { e.currentTarget.style.display = 'none'; }} />
                                                        ) : (
                                                            <span className="et-home-deploy-avatar et-home-deploy-avatar--mono" aria-hidden>{avInitials}</span>
                                                        )}
                                                    </span>
                                                    <span className="et-home-deploy-npc-name">{c.name}</span>
                                                    <span className={`et-home-deploy-check ${active ? 'is-on' : ''}`} />
                                                </GhostButton>
                                            );
                                        })}
                                    </div>
                                </div>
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
                                    {usePersonaInWorld ? (
                                        personaOptions.length ? (
                                            <CustomSelect
                                                value={selectedPersonaId || ''}
                                                onChange={(v) => setSelectedPersonaId(v || null)}
                                                options={[
                                                    { label: 'No persona', value: '' },
                                                    ...personaOptions.map((p) => ({
                                                        label: p.name,
                                                        value: String(p.char_id || ''),
                                                    })),
                                                ]}
                                            />
                                        ) : (
                                            <GhostButton
                                                type="button"
                                                className="et-home-deploy-studio-link"
                                                onClick={() => {
                                                    onCreatePersona?.();
                                                    onClose();
                                                }}
                                            >
                                                Create in Studio →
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
                        ) : step === 2 ? (
                            <section className="et-home-deploy-section">
                                <h3 className="et-home-deploy-section__label">Step 2: Mechanics</h3>
                                {renderSystemsAndRules('world', String(world?.id || '').trim().toLowerCase())}
                                <div className="et-home-deploy-actions">
                                    <GhostButton type="button" onClick={() => setStep(1)}>
                                        Back
                                    </GhostButton>
                                    <PrimaryButton type="button" onClick={() => setStep(3)}>
                                        Next
                                    </PrimaryButton>
                                </div>
                            </section>
                        ) : (
                            <section className="et-home-deploy-section">
                                <h3 className="et-home-deploy-section__label">Step 3: Scene</h3>
                                <label className="et-home-deploy-scene-label" htmlFor="et-deploy-scene">
                                    Opening scene
                                </label>
                                <input
                                    id="et-deploy-scene"
                                    type="text"
                                    className="et-home-deploy-search et-home-deploy-scene-input"
                                    value={scene}
                                    onChange={(e) => setScene(e.target.value)}
                                    placeholder="Where does the story begin?"
                                />
                                <div className="et-home-deploy-actions">
                                    <GhostButton type="button" onClick={() => setStep(2)}>
                                        Back
                                    </GhostButton>
                                    <PrimaryButton type="button" disabled={!selectedPc} onClick={startWorldSession}>
                                        Start session
                                    </PrimaryButton>
                                </div>
                            </section>
                        )}
                    </div>
                ) : (
                    <div className="et-home-deploy-sections">
                        {step === 1 ? (
                            <section className="et-home-deploy-section">
                                <h3 className="et-home-deploy-section__label">Step 1: You</h3>
                                <label className="et-home-deploy-scene-label" htmlFor="et-deploy-player-name">
                                    Your name
                                </label>
                                <input
                                    id="et-deploy-player-name"
                                    type="text"
                                    className="et-home-deploy-search et-home-deploy-scene-input"
                                    value={playerName}
                                    onChange={(e) => setPlayerName(e.target.value)}
                                    placeholder="How should they address you?"
                                    autoComplete="nickname"
                                />
                                {personaOptions.length ? (
                                    <>
                                        <h4 className="et-home-deploy-subhead">Or pick a saved persona</h4>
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
                                                            onClick={() => {
                                                                const pid = String(p.char_id || '');
                                                                setSelectedPersonaId(pid);
                                                                setPlayerName(String(p.name || '').trim());
                                                            }}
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
                                        <p className="et-home-deploy-persona-hint">
                                            No saved personas yet.
                                        </p>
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
                                <div className="et-home-deploy-actions">
                                    <GhostButton type="button" onClick={onClose}>Cancel</GhostButton>
                                    <PrimaryButton type="button" disabled={!hasPlayerName} onClick={() => setStep(2)}>Next</PrimaryButton>
                                </div>
                            </section>
                        ) : step === 2 ? (
                            <section className="et-home-deploy-section">
                                <h3 className="et-home-deploy-section__label">Step 2: Mechanics</h3>
                                {renderSystemsAndRules('character', charLabel(persona))}
                                <div className="et-home-deploy-actions">
                                    <GhostButton type="button" onClick={() => setStep(1)}>Back</GhostButton>
                                    <PrimaryButton type="button" onClick={() => setStep(3)}>Next</PrimaryButton>
                                </div>
                            </section>
                        ) : (
                            <section className="et-home-deploy-section">
                                <h3 className="et-home-deploy-section__label">Step 3: Scene</h3>
                                <label className="et-home-deploy-scene-label" htmlFor="et-deploy-scene-dm">Opening scene</label>
                                <input
                                    id="et-deploy-scene-dm"
                                    type="text"
                                    className="et-home-deploy-search et-home-deploy-scene-input"
                                    value={scene}
                                    onChange={(e) => setScene(e.target.value)}
                                    placeholder="Where does the chat begin?"
                                />
                                <div className="et-home-deploy-actions">
                                    <GhostButton type="button" onClick={() => setStep(2)}>Back</GhostButton>
                                    <PrimaryButton type="button" disabled={!hasPlayerName} onClick={startCharacterSession}>Start session</PrimaryButton>
                                </div>
                            </section>
                        )}
                    </div>
                )}
            </div>
        </div>
    );
}
