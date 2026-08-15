import './home.css';
import { useEffect, useMemo, useState } from 'react';
import GhostButton from '../components/ui/GhostButton';
import HomeCardButton from '../components/ui/HomeCardButton';
import PrimaryButton from '../components/ui/PrimaryButton';
import { Icons } from '../components/ui/Icons';
import LibraryRulesSection from '../components/library/LibraryRulesSection';
import { resolvePortraitUrl } from '../utils/portraitUrl';
import { normalizeStartingScenarios } from '../studio/utils/startingScenarios';
import {
    PROFILE_CASUAL,
    PROFILE_SIMULATION,
    loadPlayProfile,
    savePlayProfile,
    systemsForProfile,
    isSimulationProfile,
    DM_SYSTEMS,
} from '../utils/playProfile';
import { defaultSceneForWorld, loadDeployPrefs, saveDeployPrefs } from '../utils/deployPrefs';

/** Below this many rows a filter box costs more attention than it saves. */
const SEARCH_MIN_ROWS = 8;

function slugifyPersonaName(name) {
    return String(name || '')
        .trim()
        .toLowerCase()
        .replace(/[^a-z0-9]+/g, '_')
        .replace(/^_+|_+$/g, '')
        .slice(0, 48) || 'player';
}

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

function personaOptionPortrait(persona, apiBase) {
    return resolvePortraitUrl(
        persona?.portrait_url || persona?.portrait,
        apiBase,
        persona?.world_id || 'standalone',
    );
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
    const [pcSource, setPcSource] = useState('persona');
    const [scene, setScene] = useState('Open scene');
    const [chapterName, setChapterName] = useState('');
    const [chaptersEnabled, setChaptersEnabled] = useState(false);
    const [location, setLocation] = useState('');
    const [locationQuery, setLocationQuery] = useState('');
    const [selectedStructuredLocation, setSelectedStructuredLocation] = useState('');
    const [startingScenario, setStartingScenario] = useState('');
    const [dmName, setDmName] = useState('');
    const [selectedScenarioKey, setSelectedScenarioKey] = useState('custom');
    const [characterScenarios, setCharacterScenarios] = useState([]);
    const [scenariosLoading, setScenariosLoading] = useState(false);
    const [playProfile, setPlayProfile] = useState(() => loadPlayProfile());
    const [systems, setSystems] = useState(() => systemsForProfile(loadPlayProfile()));
    const [inlinePersonaName, setInlinePersonaName] = useState('');
    const [personaCreateBusy, setPersonaCreateBusy] = useState(false);
    const [personaCreateError, setPersonaCreateError] = useState('');

    const isCasual = playProfile === PROFILE_CASUAL;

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
        setLocationQuery('');
        setSelectedStructuredLocation('');
        setSelectedPc(null);
        setSelectedNpcs([]);
        setSelectedPersonaId(null);
        setPlayerName('');
        setPcSource('persona');
        setScene('Open scene');
        setLocation('');
        setSelectedStructuredLocation('');
        setStartingScenario('');
        setDmName(mode === 'persona' ? charLabel(persona) : '');
        setSelectedScenarioKey('custom');
        setCharacterScenarios([]);
        const profile = loadPlayProfile();
        setPlayProfile(profile);
        setSystems(systemsForProfile(profile, { characterDm: mode === 'persona' }));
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
            .filter((r) => String(r.type || '').toLowerCase() !== 'persona')
            .map((r) => ({
                ...r,
                mruScore: scoreCharacterMru(savedSessions, worldId, r.char_key, r.name),
            }))
            .sort((a, b) => {
                if (b.mruScore !== a.mruScore) return b.mruScore - a.mruScore;
                return charLabel(a).localeCompare(charLabel(b));
            });
    }, [catalog?.personas, world?.id, savedSessions]);

    const libraryPersonas = useMemo(() => {
        const fromCatalog = catalog?.library_personas;
        if (Array.isArray(fromCatalog) && fromCatalog.length) return fromCatalog;
        return (personaOptions || []).map((p) => ({
            char_id: p.char_id,
            char_key: p.char_id,
            name: p.name,
            portrait: p.portrait_url || p.portrait,
            world_id: 'standalone',
            type: 'persona',
        }));
    }, [catalog?.library_personas, personaOptions]);

    const filteredPc = useMemo(() => {
        const q = pcQuery.trim().toLowerCase();
        if (!q) return allCharsInWorld;
        return allCharsInWorld.filter((c) => charLabel(c).toLowerCase().includes(q));
    }, [allCharsInWorld, pcQuery]);

    useEffect(() => {
        if (mode !== 'world' || !world?.id) return;
        const prefs = loadDeployPrefs(world.id);
        const npcKeyList = Array.isArray(prefs.npcKeys) ? prefs.npcKeys : [];
        const source = prefs.pcSource || 'persona';

        if (source === 'world_character' && prefs.shellKey) {
            const shell = String(prefs.shellKey).trim().toLowerCase();
            const match = allCharsInWorld.find(
                (c) => String(c.char_key || '').trim().toLowerCase() === shell,
            );
            if (match) {
                setPcSource('world_character');
                setSelectedPc(match);
                setSelectedPersonaId(null);
            }
        } else if (prefs.personaId) {
            setPcSource('persona');
            setSelectedPersonaId(String(prefs.personaId));
            setSelectedPc(null);
        } else {
            const defaultPersona = (libraryPersonas || []).find((p) => p.is_default || p.default_persona);
            if (defaultPersona) {
                setPcSource('persona');
                setSelectedPersonaId(String(defaultPersona.char_id || defaultPersona.char_key || ''));
                setSelectedPc(null);
            }
        }

        if (npcKeyList.length) {
            setSelectedNpcs(
                allCharsInWorld.filter((c) => npcKeyList.includes(String(c.char_key || '').toLowerCase())),
            );
        }
        const nextScene = defaultSceneForWorld(world, prefs);
        setScene(nextScene);
        // Restore a saved scene that names a real location as a list selection, so it
        // does not reappear as free text in the "somewhere else" box.
        const knownLocations = Array.isArray(world?.locations) ? world.locations : [];
        const match = knownLocations.find(
            (row) => String(row?.name || '').trim().toLowerCase() === nextScene.trim().toLowerCase(),
        );
        setSelectedStructuredLocation(match ? String(match.name).trim() : '');

        const scenarioKey = prefs.startingScenarioKey || 'custom';
        setSelectedScenarioKey(scenarioKey);
        // Preset prose is looked up by key, so only genuine custom text is restored.
        setStartingScenario(scenarioKey === 'custom' ? String(prefs.startingScenario || '').trim() : '');
    }, [mode, world?.id, allCharsInWorld, libraryPersonas]);

    useEffect(() => {
        if (mode !== 'world' || step !== 1 || pcSource !== 'persona') return;
        if (libraryPersonas.length === 1 && !selectedPersonaId) {
            setSelectedPersonaId(String(libraryPersonas[0].char_id || libraryPersonas[0].char_key));
        }
    }, [mode, step, pcSource, libraryPersonas, selectedPersonaId]);

    const filteredNpc = useMemo(() => {
        const q = npcQuery.trim().toLowerCase();
        const pcKey = pcSource === 'world_character' && selectedPc
            ? String(selectedPc.char_key || '').toLowerCase()
            : String(selectedPersonaId || '').toLowerCase();
        return allCharsInWorld.filter((c) => {
            if (pcKey && String(c.char_key || '').toLowerCase() === pcKey) return false;
            if (selectedPc && c.char_key === selectedPc.char_key) return false;
            if (!q) return true;
            return charLabel(c).toLowerCase().includes(q);
        });
    }, [allCharsInWorld, npcQuery, selectedPc, selectedPersonaId, pcSource]);

    const filteredLibraryPersonas = useMemo(() => {
        const q = personaQuery.trim().toLowerCase();
        return (libraryPersonas || []).filter((p) => {
            const nm = charLabel(p).toLowerCase();
            return !q || nm.includes(q);
        });
    }, [libraryPersonas, personaQuery]);

    const worlds = catalog?.worlds || [];
    const characterDmSourceWorldId = useMemo(() => {
        const wid = String(persona?.world_id || '').trim().toLowerCase();
        return wid || 'standalone';
    }, [persona?.world_id]);

    const locationSourceWorld = useMemo(() => {
        if (mode === 'world' && world?.id) return world;
        if (mode === 'persona') {
            const wid = characterDmSourceWorldId;
            if (!wid || wid === 'standalone') return null;
            return (catalog?.worlds || []).find(
                (w) => String(w.id || '').toLowerCase() === wid,
            ) || null;
        }
        return null;
    }, [mode, world, catalog?.worlds, characterDmSourceWorldId]);

    const structuredLocations = useMemo(() => {
        const rows = Array.isArray(locationSourceWorld?.locations) ? locationSourceWorld.locations : [];
        return rows
            .map((row) => ({
                name: String(row?.name || '').trim(),
                parent: String(row?.parent || '').trim(),
                description: String(row?.description || '').trim(),
            }))
            .filter((row) => row.name)
            .sort((a, b) => a.name.localeCompare(b.name));
    }, [locationSourceWorld?.locations]);

    const filteredStructuredLocations = useMemo(() => {
        const q = locationQuery.trim().toLowerCase();
        if (!q) return structuredLocations;
        return structuredLocations.filter((loc) =>
            loc.name.toLowerCase().includes(q)
            || loc.parent.toLowerCase().includes(q)
            || loc.description.toLowerCase().includes(q),
        );
    }, [structuredLocations, locationQuery]);

    const worldScenarioPresets = useMemo(() => {
        if (mode !== 'world') return [];
        return normalizeStartingScenarios({
            starting_scenarios: locationSourceWorld?.starting_scenarios,
        });
    }, [mode, locationSourceWorld?.starting_scenarios]);

    // A search box for a handful of rows is more clutter than help.
    const showLocationSearch = structuredLocations.length > SEARCH_MIN_ROWS;

    const activeScenarioPresets = mode === 'world' ? worldScenarioPresets : characterScenarios;

    /**
     * The scenario actually sent to init. Presets are referenced by key rather
     * than copied into the textarea, so the panel never shows the same prose twice.
     */
    const effectiveScenario = useMemo(() => {
        if (selectedScenarioKey === 'custom') return String(startingScenario || '').trim();
        const preset = (activeScenarioPresets || [])[Number(selectedScenarioKey)];
        return String(preset?.scenario || '').trim();
    }, [selectedScenarioKey, startingScenario, activeScenarioPresets]);

    const characterDmTargetKey = useMemo(
        () => String(persona?.char_key || persona?.char_id || persona?.name || '').trim().toLowerCase(),
        [persona?.char_key, persona?.char_id, persona?.name],
    );

    const applyScenarioPresets = (presets) => {
        const rows = Array.isArray(presets) ? presets.filter((p) => p?.scenario) : [];
        setCharacterScenarios(rows);
        if (rows.length) {
            setStartingScenario(rows[0].scenario);
            setSelectedScenarioKey('0');
        } else {
            setStartingScenario('');
            setSelectedScenarioKey('custom');
        }
    };

    useEffect(() => {
        if (mode !== 'persona' || !characterDmTargetKey) {
            setCharacterScenarios([]);
            return;
        }
        const catalogPresets = normalizeStartingScenarios({
            starting_scenarios: persona?.starting_scenarios,
            scenario: persona?.scenario,
        });
        if (catalogPresets.length) {
            applyScenarioPresets(catalogPresets);
            setScenariosLoading(false);
            return;
        }
        let cancelled = false;
        setScenariosLoading(true);
        (async () => {
            try {
                const base = String(apiBase || '').replace(/\/$/, '');
                const r = await fetch(
                    `${base}/api/studio/character?world_id=${encodeURIComponent(characterDmSourceWorldId)}&char_id=${encodeURIComponent(characterDmTargetKey)}`,
                );
                if (!r.ok) throw new Error('load failed');
                const data = await r.json();
                if (cancelled) return;
                applyScenarioPresets(normalizeStartingScenarios(data?.character || {}));
            } catch {
                if (!cancelled) applyScenarioPresets([]);
            } finally {
                if (!cancelled) setScenariosLoading(false);
            }
        })();
        return () => {
            cancelled = true;
        };
    }, [mode, apiBase, characterDmSourceWorldId, characterDmTargetKey, persona?.starting_scenarios, persona?.scenario]);

    const filteredPersonas = useMemo(() => {
        const q = personaQuery.trim().toLowerCase();
        return (personaOptions || []).filter((p) => {
            const nm = String(p.name || '').toLowerCase();
            return !q || nm.includes(q);
        });
    }, [personaOptions, personaQuery]);

    const selectedPersona = useMemo(
        () => (libraryPersonas || []).find(
            (p) => String(p.char_id || p.char_key) === String(selectedPersonaId),
        ) || null,
        [libraryPersonas, selectedPersonaId],
    );

    const worldStepTotal = isSimulationProfile(playProfile) ? 3 : 2;
    const worldDisplayStep = mode === 'world'
        ? Math.min(step, worldStepTotal)
        : step;
    const personaStepTotal = isSimulationProfile(playProfile) ? 4 : 2;
    const personaDisplayStep = mode === 'persona'
        ? (step === 4 ? 4 : step === 3 ? (isCasual ? 2 : 3) : step === 2 ? 2 : 1)
        : step;

    const goWorldNextFromYou = () => {
        setStep(2);
    };

    const goWorldBackFromLocation = () => {
        if (isSimulationProfile(playProfile)) setStep(2);
        else setStep(1);
    };

    const goPersonaNextFromYou = () => {
        if (isSimulationProfile(playProfile)) setStep(2);
        else setStep(3);
    };

    const goPersonaBackFromScenario = () => {
        if (isSimulationProfile(playProfile)) setStep(2);
        else setStep(1);
    };

    const canProceedWorld = pcSource === 'world_character'
        ? Boolean(selectedPc)
        : Boolean(selectedPersona);

    const persistWorldDeployPrefs = (patch) => {
        const wid = String(world?.id || '').toLowerCase();
        if (!wid) return;
        saveDeployPrefs(wid, {
            pcSource,
            scene: scene.trim() || 'Open scene',
            npcKeys: selectedNpcs.map((c) => String(c.char_key || c.name || '').toLowerCase()).filter(Boolean),
            ...patch,
        });
    };

    const trimmedPlayerName = String(playerName || '').trim();
    const hasPlayerName = trimmedPlayerName.length > 0;

    useEffect(() => {
        if (mode !== 'persona') return;
        const nm = String(selectedPersona?.name || '').trim();
        if (nm) setPlayerName(nm);
    }, [mode, selectedPersona?.char_id, selectedPersona?.name]);

    const startWorldSession = () => {
        const wid = String(world?.id || '').toLowerCase();
        const npcKeys = selectedNpcs
            .map((c) => String(c.char_key || c.name || '').toLowerCase())
            .filter(Boolean);
        const scenarioText = effectiveScenario;
        const sceneText = (selectedStructuredLocation || scene).trim() || 'Open scene';
        const scenarioPatch = {
            scene: sceneText,
            ...(scenarioText ? { startingScenario: scenarioText, startingScenarioKey: selectedScenarioKey } : {}),
        };

        if (pcSource === 'world_character' && selectedPc) {
        const pcKey = String(selectedPc.char_key || selectedPc.name || '').toLowerCase();
            persistWorldDeployPrefs({
                pcSource: 'world_character',
                shellKey: pcKey,
                personaId: null,
                ...scenarioPatch,
            });
        onLaunchInit({
                world: wid,
            user_character: pcKey,
                characters: [...new Set([pcKey, ...npcKeys].filter((k) => k !== pcKey))],
                scene: sceneText,
                ...(chaptersEnabled
                    ? {
                        chapters_enabled: true,
                        ...(chapterName.trim() ? { start_chapter_name: chapterName.trim() } : {}),
                    }
                    : { chapters_enabled: false }),
                ...(scenarioText ? { starting_scenario: scenarioText } : {}),
            use_inventory: Boolean(systems.inventory),
            systems,
                play_profile: playProfile,
                skipRosterCheck: true,
            });
            onClose();
            return;
        }

        if (!selectedPersona) return;
        const personaKey = String(selectedPersona.char_id || selectedPersona.char_key || '').toLowerCase();
        persistWorldDeployPrefs({
            pcSource: 'persona',
            personaId: personaKey,
            shellKey: null,
            ...scenarioPatch,
        });
        onLaunchInit({
            world: wid,
            user_character: personaKey,
            characters: [...new Set([personaKey, ...npcKeys].filter(Boolean))],
            persona_id: personaKey,
            scene: sceneText,
            ...(chaptersEnabled
                ? {
                    chapters_enabled: true,
                    ...(chapterName.trim() ? { start_chapter_name: chapterName.trim() } : {}),
                }
                : { chapters_enabled: false }),
            ...(scenarioText ? { starting_scenario: scenarioText } : {}),
            use_inventory: Boolean(systems.inventory),
            systems,
            play_profile: playProfile,
            skipRosterCheck: true,
        });
        onClose();
    };

    const startCharacterSession = (dmLabelOverride) => {
        const sourceWorldId = characterDmSourceWorldId;
        const sourceTargetKey = String(persona?.char_key || persona?.char_id || persona?.name || '')
            .trim()
            .toLowerCase();
        const selectedPersonaKey = String(selectedPersona?.char_id || selectedPersona?.char_key || '').trim().toLowerCase();
        const targetKey = sourceTargetKey;
        if (!targetKey || !hasPlayerName) return;
        const playerKey = selectedPersonaKey || 'you';
        const locationText = (selectedStructuredLocation || location).trim() || 'Open scene';
        const scenarioText = effectiveScenario;
        const label = String(dmLabelOverride || dmName.trim() || charLabel(persona) || 'Character DM').trim();
        const dmSystems = isCasual ? { ...DM_SYSTEMS } : systems;
        const dmProfile = isCasual ? PROFILE_CASUAL : playProfile;
        onLaunchInit({
            world: sourceWorldId,
            user_character: playerKey,
            user_character_label: trimmedPlayerName,
            characters: [],
            persona_id: selectedPersonaKey || null,
            chat_mode: 'character_dm',
            target_character_id: targetKey,
            target_world_id: sourceWorldId,
            scene: locationText,
            ...(chaptersEnabled
                ? {
                    chapters_enabled: true,
                    ...(chapterName.trim() ? { start_chapter_name: chapterName.trim() } : {}),
                }
                : { chapters_enabled: false }),
            ...(scenarioText ? { starting_scenario: scenarioText } : {}),
            session_label: label,
            use_inventory: Boolean(dmSystems.inventory),
            systems: dmSystems,
            play_profile: dmProfile,
            skipRosterCheck: true,
        });
        onClose();
    };

    const createInlinePersona = async (andLaunch = false) => {
        const nm = String(inlinePersonaName || '').trim();
        if (!nm) {
            setPersonaCreateError('Enter a name for your persona.');
            return null;
        }
        setPersonaCreateBusy(true);
        setPersonaCreateError('');
        const charKey = slugifyPersonaName(nm);
        try {
            const base = String(apiBase || '').replace(/\/$/, '');
            const res = await fetch(`${base}/api/studio/character/save`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({
                    world_id: 'standalone',
                    char_key: charKey,
                    character: {
                        name: nm,
                        type: 'persona',
                        speech_style: 'Natural, conversational.',
                    },
                    is_override: false,
                }),
            });
            if (!res.ok) {
                const t = await res.text();
                throw new Error(t || `HTTP ${res.status}`);
            }
            const data = await res.json();
            const pid = String(data.char_key || charKey);
            setSelectedPersonaId(pid);
            setPersonaOptions((prev) => {
                const next = [...(prev || [])];
                if (!next.some((p) => String(p.char_id) === pid)) {
                    next.push({ char_id: pid, name: nm, world_id: 'standalone' });
                }
                return next;
            });
            if (andLaunch && mode === 'world') {
                const personaKey = pid.toLowerCase();
                persistWorldDeployPrefs({
                    pcSource: 'persona',
                    personaId: personaKey,
                    shellKey: null,
                });
                onLaunchInit({
                    world: String(world?.id || '').toLowerCase(),
                    user_character: personaKey,
                    characters: [personaKey],
                    persona_id: personaKey,
            scene: (selectedStructuredLocation || scene).trim() || 'Open scene',
            use_inventory: Boolean(systems.inventory),
                    systems: isCasual ? systemsForProfile(PROFILE_CASUAL) : systems,
                    play_profile: playProfile,
            skipRosterCheck: true,
        });
        onClose();
            }
            return pid;
        } catch (err) {
            setPersonaCreateError(String(err?.message || 'Could not create persona.'));
            return null;
        } finally {
            setPersonaCreateBusy(false);
        }
    };

    const playWorldNowFromStep1 = () => {
        if (!canProceedWorld) return;
        setScene((prev) => prev.trim() || 'Open scene');
        startWorldSession();
    };

    const toggleSystem = (key) => {
        setSystems((prev) => {
            const next = { ...prev, [key]: !prev[key] };
            if (key === 'referenced_entities' && !next.referenced_entities) {
                next.referenced_entities_semantic = false;
            }
            return next;
        });
    };

    const onProfileChange = (nextProfile) => {
        const profile = nextProfile === PROFILE_SIMULATION ? PROFILE_SIMULATION : PROFILE_CASUAL;
        setPlayProfile(profile);
        savePlayProfile(profile);
        setSystems(systemsForProfile(profile, { characterDm: mode === 'persona' }));
    };

    const renderLocationFields = ({
        value,
        onValueChange,
        textInputId,
        placeholder = 'Type a location…',
    }) => {
        const hasStructured = structuredLocations.length > 0;
        // No structured pick means the free-text box is the answer, so it is the
        // only thing that ever shows there. Picking from the list hides it.
        const isCustom = !selectedStructuredLocation;
        return (
        <>
            <h4 className="et-home-deploy-subhead">Location</h4>
            {hasStructured ? (
                <div className="et-home-deploy-list-scroll et-home-deploy-list-scroll--npc">
                    <div className="et-home-deploy-npc-list">
                        {showLocationSearch ? (
                            <input
                                type="text"
                                className="et-home-deploy-search"
                                placeholder="Search…"
                                value={locationQuery}
                                onChange={(e) => setLocationQuery(e.target.value)}
                                aria-label="Search locations"
                            />
                        ) : null}
                        {filteredStructuredLocations.map((loc) => {
                            const active = selectedStructuredLocation === loc.name;
                            return (
                                <GhostButton
                                    key={loc.name}
                                    type="button"
                                    className={`et-home-deploy-loc-row ${active ? 'is-selected' : ''}`}
                                    onMouseDown={(e) => e.preventDefault()}
                                    onClick={() => {
                                        setSelectedStructuredLocation(loc.name);
                                        onValueChange(loc.name);
                                    }}
                                >
                                    <span className="et-home-deploy-loc-text">
                                        <span className="et-home-deploy-npc-name">{loc.name}</span>
                                        {loc.parent ? (
                                            <span className="et-home-deploy-row__sub">{loc.parent}</span>
                                        ) : null}
                                    </span>
                                    <span className={`et-home-deploy-check ${active ? 'is-on' : ''}`} aria-hidden />
                                </GhostButton>
                            );
                        })}
                        <GhostButton
                            type="button"
                            className={`et-home-deploy-loc-row ${isCustom ? 'is-selected' : ''}`}
                            onMouseDown={(e) => e.preventDefault()}
                            onClick={() => {
                                setSelectedStructuredLocation('');
                                onValueChange('');
                            }}
                        >
                            <span className="et-home-deploy-loc-text">
                                <span className="et-home-deploy-npc-name">Somewhere else…</span>
                            </span>
                            <span className={`et-home-deploy-check ${isCustom ? 'is-on' : ''}`} aria-hidden />
                        </GhostButton>
                    </div>
                </div>
            ) : null}
            {isCustom ? (
                <input
                    id={textInputId}
                    type="text"
                    className="et-home-deploy-search et-home-deploy-scene-input"
                    value={value}
                    onChange={(e) => onValueChange(e.target.value)}
                    placeholder={placeholder}
                    aria-label="Location"
                />
            ) : null}
        </>
        );
    };

    const renderScenarioFields = ({
        fieldId,
        presets = [],
        loading = false,
        placeholder = 'Opening tone and stakes…',
    }) => (
        <>
            <h4 className="et-home-deploy-subhead">Scenario</h4>
            {loading ? (
                <p className="et-home-deploy-hint">Loading scenarios…</p>
            ) : null}
            {presets.length ? (
                <div className="et-home-deploy-list-scroll et-home-deploy-list-scroll--npc">
                    <div className="et-home-deploy-list">
                        {presets.map((preset, i) => {
                            const key = String(i);
                            const active = selectedScenarioKey === key;
                            return (
                                <GhostButton
                                    key={key}
                                    type="button"
                                    className={`et-home-deploy-row ${active ? 'is-selected' : ''}`}
                                    onMouseDown={(e) => e.preventDefault()}
                                    onClick={() => setSelectedScenarioKey(key)}
                                >
                                    <span className="et-home-deploy-row__main">{preset.title}</span>
                                    <span className="et-home-deploy-row__sub">{preset.scenario}</span>
                                </GhostButton>
                            );
                        })}
                        <GhostButton
                            type="button"
                            className={`et-home-deploy-row ${selectedScenarioKey === 'custom' ? 'is-selected' : ''}`}
                            onMouseDown={(e) => e.preventDefault()}
                            onClick={() => setSelectedScenarioKey('custom')}
                        >
                            <span className="et-home-deploy-row__main">Write my own</span>
                        </GhostButton>
                    </div>
                </div>
            ) : null}
            {selectedScenarioKey === 'custom' ? (
                <textarea
                    id={fieldId}
                    className="et-home-deploy-search et-home-deploy-scene-input et-home-deploy-scenario-textarea"
                    rows={3}
                    value={startingScenario}
                    onChange={(e) => setStartingScenario(e.target.value)}
                    placeholder={placeholder}
                    aria-label="Scenario"
                />
            ) : null}
        </>
    );

    const renderPersonaScenarioFields = (fieldId = 'et-deploy-starting-scenario') => (
        <>
            {renderScenarioFields({
                fieldId,
                presets: characterScenarios,
                loading: scenariosLoading,
                placeholder: 'Opening tone and relationship…',
            })}
            {renderLocationFields({
                value: location,
                onValueChange: setLocation,
                textInputId: 'et-deploy-location',
            })}
            <label className="et-home-deploy-check">
                <input
                    type="checkbox"
                    checked={chaptersEnabled}
                    onChange={(e) => {
                        const on = e.target.checked;
                        setChaptersEnabled(on);
                        if (!on) setChapterName('');
                    }}
                />
                <span>Track chapters</span>
            </label>
            {chaptersEnabled ? (
                <>
                    <label className="et-home-deploy-subhead" htmlFor="et-deploy-chapter-name">
                        Chapter title
                    </label>
                    <input
                        id="et-deploy-chapter-name"
                        type="text"
                        className="et-home-deploy-search et-home-deploy-scene-input"
                        value={chapterName}
                        onChange={(e) => setChapterName(e.target.value)}
                        placeholder="Name chapter 1 (optional)"
                    />
                </>
            ) : null}
        </>
    );

    const trimmedDmName = String(dmName || '').trim();
    const trimmedLocation = (selectedStructuredLocation || location).trim();
    const hasDmName = trimmedDmName.length > 0;
    const scenarioSummary = effectiveScenario || '(none — model picks opening tone)';
    const locationSummary = trimmedLocation || 'Open scene (default)';

    const renderSystemsAndRules = (scope, scopeKey) => (
        <>
            <div className="et-home-deploy-profile">
                <h4 className="et-home-deploy-subhead">Play profile</h4>
                <div className="et-home-deploy-profile-toggle">
                    <label>
                        <input
                            type="radio"
                            name={`et-deploy-profile-${scope}`}
                            checked={playProfile === PROFILE_CASUAL}
                            onChange={() => onProfileChange(PROFILE_CASUAL)}
                        />
                        {' '}
                        Casual
                    </label>
                    <label>
                        <input
                            type="radio"
                            name={`et-deploy-profile-${scope}`}
                            checked={playProfile === PROFILE_SIMULATION}
                            onChange={() => onProfileChange(PROFILE_SIMULATION)}
                        />
                        {' '}
                        Simulation
                    </label>
                </div>
            </div>
            <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '0.45rem', marginTop: '0.4rem' }}>
                <label><input type="checkbox" checked={!!systems.inventory} onChange={() => toggleSystem('inventory')} /> Inventory</label>
                <label><input type="checkbox" checked={!!systems.techniques} onChange={() => toggleSystem('techniques')} /> Techniques</label>
                <label><input type="checkbox" checked={!!systems.npc_intent} onChange={() => toggleSystem('npc_intent')} /> NPC intent</label>
                <label><input type="checkbox" checked={!!systems.rules_validation} onChange={() => toggleSystem('rules_validation')} /> Rules validation</label>
                <label><input type="checkbox" checked={!!systems.analyst} onChange={() => toggleSystem('analyst')} /> Analyst</label>
                <label title="Opt-in: skip Analyst only for short, action-free turns">
                    <input
                        type="checkbox"
                        checked={!!systems.analyst_fast_path}
                        onChange={() => toggleSystem('analyst_fast_path')}
                        disabled={!systems.analyst}
                    />
                    {' '}
                    Analyst fast gate
                </label>
                <label><input type="checkbox" checked={!!systems.memory} onChange={() => toggleSystem('memory')} /> Memory</label>
                {scope === 'world' ? (
                <label title="Authored characters placed at a location join the scene when you arrive">
                    <input type="checkbox" checked={!!systems.encounters} onChange={() => toggleSystem('encounters')} />
                    {' '}
                    Encounters
                </label>
                ) : null}
                {scope === 'world' ? (
                <label><input type="checkbox" checked={!!systems.referenced_entities} onChange={() => toggleSystem('referenced_entities')} /> Referenced entities</label>
                ) : null}
                {scope === 'world' && isSimulationProfile(playProfile) ? (
                    <label>
                        <input
                            type="checkbox"
                            checked={!!systems.referenced_entities_semantic}
                            onChange={() => toggleSystem('referenced_entities_semantic')}
                            disabled={!systems.referenced_entities}
                        />
                        {' '}
                        Semantic refs
                    </label>
                ) : null}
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
                    <span className="et-home-deploy-step">
                        {mode === 'persona'
                            ? `${personaDisplayStep} / ${personaStepTotal}`
                            : `${worldDisplayStep} / ${worldStepTotal}`}
                    </span>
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
                                <div className="et-home-deploy-pc-source" role="tablist" aria-label="Who you play as">
                                    <GhostButton
                                        type="button"
                                        role="tab"
                                        aria-selected={pcSource === 'persona'}
                                        className={`et-home-deploy-pc-source__tab ${pcSource === 'persona' ? 'active' : ''}`}
                                        onClick={() => {
                                            setPcSource('persona');
                                            setSelectedPc(null);
                                        }}
                                    >
                                        Your persona
                                    </GhostButton>
                                    <GhostButton
                                        type="button"
                                        role="tab"
                                        aria-selected={pcSource === 'world_character'}
                                        className={`et-home-deploy-pc-source__tab ${pcSource === 'world_character' ? 'active' : ''}`}
                                        onClick={() => {
                                            setPcSource('world_character');
                                            setSelectedPersonaId(null);
                                        }}
                                    >
                                        World character
                                    </GhostButton>
                                </div>
                                {pcSource === 'persona' ? (
                                    <>
                                        <h4 className="et-home-deploy-subhead">Choose your persona</h4>
                                        {libraryPersonas.length > SEARCH_MIN_ROWS ? (
                                            <input
                                                type="text"
                                                className="et-home-deploy-search"
                                                placeholder="Search personas…"
                                                value={personaQuery}
                                                onChange={(e) => setPersonaQuery(e.target.value)}
                                            />
                                        ) : null}
                                        <div className="et-home-deploy-list-scroll et-home-deploy-list-scroll--pc">
                                            <div className="et-home-deploy-npc-list">
                                                {filteredLibraryPersonas.length ? filteredLibraryPersonas.map((p) => {
                                                    const pid = String(p.char_id || p.char_key || '');
                                                    const active = String(selectedPersonaId) === pid;
                                                    const avSrc = portraitUrlFor(p, apiBase, 'standalone');
                                                    const avInitials = charLabel(p).split(/\s+/).map((x) => x[0]).join('').slice(0, 2).toUpperCase();
                                                    return (
                                                        <GhostButton
                                                            key={pid}
                                                            type="button"
                                                            className={`et-home-deploy-npc-row ${active ? 'is-selected' : ''}`}
                                                            onMouseDown={(e) => e.preventDefault()}
                                                            onClick={() => {
                                                                setPcSource('persona');
                                                                setSelectedPersonaId(pid);
                                                                setSelectedPc(null);
                                                            }}
                                                        >
                                                            <span className="et-home-deploy-avatar-wrap">
                                                                {avSrc ? (
                                                                    <img src={avSrc} alt="" className="et-home-deploy-avatar" onError={(e) => { e.currentTarget.style.display = 'none'; }} />
                                                                ) : (
                                                                    <span className="et-home-deploy-avatar et-home-deploy-avatar--mono" aria-hidden>{avInitials}</span>
                                                                )}
                                                            </span>
                                                            <span className="et-home-deploy-npc-name">
                                                                {charLabel(p)}
                                                                {p.is_default || p.default_persona ? (
                                                                    <span className="et-home-deploy-persona-default"> (default)</span>
                                                                ) : null}
                                                            </span>
                                                            <span className={`et-home-deploy-check ${active ? 'is-on' : ''}`} />
                                                        </GhostButton>
                                                    );
                                                }) : (
                                                    <div className="et-home-deploy-empty-state">
                                                        <label className="et-home-deploy-subhead" htmlFor="et-deploy-inline-persona">
                                                            Your name
                                                        </label>
                                                        <input
                                                            id="et-deploy-inline-persona"
                                                            type="text"
                                                            className="et-home-deploy-search et-home-deploy-scene-input"
                                                            value={inlinePersonaName}
                                                            onChange={(e) => setInlinePersonaName(e.target.value)}
                                                            placeholder="How should NPCs address you?"
                                                            disabled={personaCreateBusy}
                                                        />
                                                        {personaCreateError ? (
                                                            <p className="et-home-deploy-hint et-home-deploy-hint--error">{personaCreateError}</p>
                                                        ) : null}
                                                        <div className="et-home-deploy-inline-persona-actions">
                                                            <PrimaryButton
                                                                type="button"
                                                                disabled={personaCreateBusy || !inlinePersonaName.trim()}
                                                                onClick={() => createInlinePersona(false)}
                                                            >
                                                                {personaCreateBusy ? 'Creating…' : 'Create persona'}
                                                            </PrimaryButton>
                                                            <GhostButton
                                                                type="button"
                                                                className="et-home-deploy-studio-link"
                                                                onClick={() => {
                                                                    onCreatePersona?.();
                                                                    onClose();
                                                                }}
                                                            >
                                                                Studio →
                                                            </GhostButton>
                                                        </div>
                                                    </div>
                                                )}
                                            </div>
                                        </div>
                                    </>
                                ) : (
                                    <>
                                        <h4 className="et-home-deploy-subhead">Play as</h4>
                                {allCharsInWorld.length > SEARCH_MIN_ROWS ? (
                                <input
                                    type="text"
                                    className="et-home-deploy-search"
                                    placeholder="Search characters…"
                                    value={pcQuery}
                                    onChange={(e) => setPcQuery(e.target.value)}
                                />
                                ) : null}
                                <div className="et-home-deploy-list-scroll et-home-deploy-list-scroll--pc">
                                    <div className="et-home-deploy-npc-list">
                                                {filteredPc.length ? filteredPc.map((c) => {
                                            const active = selectedPc?.char_key === c.char_key;
                                            const avSrc = portraitUrlFor(c, apiBase, world?.id);
                                                    const avInitials = charLabel(c).split(/\s+/).map((x) => x[0]).join('').slice(0, 2).toUpperCase();
                                            return (
                                                <GhostButton
                                                    key={`${c.world_id}:${c.char_key}`}
                                                    type="button"
                                                    className={`et-home-deploy-npc-row ${active ? 'is-selected' : ''}`}
                                                    onMouseDown={(e) => e.preventDefault()}
                                                    onClick={() => {
                                                                setPcSource('world_character');
                                                        setSelectedPc(c);
                                                                setSelectedPersonaId(null);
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
                                                }) : (
                                                    <p className="et-home-deploy-persona-hint">No characters yet.</p>
                                                )}
                                    </div>
                                </div>
                                    </>
                                )}
                                <h4 className="et-home-deploy-subhead et-home-deploy-subhead--npcs">Choose NPCs in scene</h4>
                                {filteredNpc.length > SEARCH_MIN_ROWS || npcQuery ? (
                                <input
                                    type="text"
                                    className="et-home-deploy-search"
                                    placeholder="Search NPCs…"
                                    value={npcQuery}
                                    onChange={(e) => setNpcQuery(e.target.value)}
                                />
                                ) : null}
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
                                <div className="et-home-deploy-actions">
                                    <GhostButton type="button" onClick={onClose}>
                                        Cancel
                                    </GhostButton>
                                    {isCasual ? (
                                        <PrimaryButton
                                            type="button"
                                            disabled={!canProceedWorld || personaCreateBusy}
                                            onClick={playWorldNowFromStep1}
                                        >
                                            Play now
                                        </PrimaryButton>
                                    ) : null}
                                    <PrimaryButton
                                        type="button"
                                        disabled={!canProceedWorld || personaCreateBusy}
                                        onClick={goWorldNextFromYou}
                                    >
                                        Next
                                    </PrimaryButton>
                                </div>
                            </section>
                        ) : step === 2 && isSimulationProfile(playProfile) ? (
                            <section className="et-home-deploy-section">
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
                        ) : (step === 2 && isCasual) || step === 3 ? (
                            <section className="et-home-deploy-section">
                                {renderScenarioFields({
                                    fieldId: 'et-deploy-world-scenario',
                                    presets: worldScenarioPresets,
                                })}
                                {renderLocationFields({
                                    value: scene,
                                    onValueChange: setScene,
                                    textInputId: 'et-deploy-scene',
                                    placeholder: 'Where does it begin?',
                                })}
                                <label className="et-home-deploy-check">
                                    <input
                                        type="checkbox"
                                        checked={chaptersEnabled}
                                        onChange={(e) => {
                                            const on = e.target.checked;
                                            setChaptersEnabled(on);
                                            if (!on) setChapterName('');
                                        }}
                                    />
                                    <span>Track chapters</span>
                                </label>
                                {chaptersEnabled ? (
                                    <>
                                        <label className="et-home-deploy-subhead" htmlFor="et-deploy-world-chapter-name">
                                            Chapter title
                                </label>
                                <input
                                            id="et-deploy-world-chapter-name"
                                    type="text"
                                    className="et-home-deploy-search et-home-deploy-scene-input"
                                            value={chapterName}
                                            onChange={(e) => setChapterName(e.target.value)}
                                            placeholder="Name chapter 1 (optional)"
                                        />
                                    </>
                                ) : null}
                                <div className="et-home-deploy-actions">
                                    <GhostButton type="button" onClick={goWorldBackFromLocation}>
                                        Back
                                    </GhostButton>
                                    <PrimaryButton
                                        type="button"
                                        disabled={!canProceedWorld}
                                        onClick={startWorldSession}
                                    >
                                        Start session
                                    </PrimaryButton>
                                </div>
                            </section>
                        ) : null}
                    </div>
                ) : (
                    <div className="et-home-deploy-sections">
                        {step === 1 ? (
                            <section className="et-home-deploy-section">
                                <label className="et-home-deploy-subhead" htmlFor="et-deploy-player-name">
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
                                        {personaOptions.length > SEARCH_MIN_ROWS ? (
                                        <input
                                            type="text"
                                                className="et-home-deploy-search et-home-deploy-scene-input"
                                                placeholder="Search personas…"
                                            value={personaQuery}
                                            onChange={(e) => setPersonaQuery(e.target.value)}
                                        />
                                        ) : null}
                                        <div className="et-home-deploy-grid-scroll">
                                            <div className="et-home-deploy-grid">
                                                {filteredPersonas.map((p) => {
                                                    const active = String(selectedPersonaId || '') === String(p.char_id || '');
                                                    const portrait = personaOptionPortrait(p, apiBase);
                                                    const initials = String(p.name || '?')
                                                        .split(/\s+/)
                                                        .map((n) => n[0])
                                                        .join('')
                                                        .slice(0, 2)
                                                        .toUpperCase();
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
                                                            <div className="et-home-card__body">
                                                                {portrait ? (
                                                                    <div
                                                                        className="et-home-card__img"
                                                                        style={{ backgroundImage: `url(${portrait})` }}
                                                                    />
                                                                ) : (
                                                                    <div className="et-home-card__monogram">{initials}</div>
                                                                )}
                                                            </div>
                                                            <div className="et-home-card__info">
                                                            <span className="et-home-card__title">{p.name}</span>
                                                            </div>
                                                        </HomeCardButton>
                                                    );
                                                })}
                                            </div>
                                        </div>
                                    </>
                                ) : (
                                    <div className="et-home-deploy-empty-state">
                                        <p className="et-home-deploy-persona-hint">No personas yet.</p>
                                        <GhostButton
                                            type="button"
                                            className="et-home-deploy-studio-link"
                                            onClick={() => {
                                                onCreatePersona?.();
                                                onClose();
                                            }}
                                        >
                                            Create persona →
                                        </GhostButton>
                                    </div>
                                )}
                                <div className="et-home-deploy-actions">
                                    <GhostButton type="button" onClick={onClose}>Cancel</GhostButton>
                                    <PrimaryButton type="button" disabled={!hasPlayerName} onClick={goPersonaNextFromYou}>
                                        Next
                                    </PrimaryButton>
                                </div>
                            </section>
                        ) : step === 2 && isSimulationProfile(playProfile) ? (
                            <section className="et-home-deploy-section">
                                {renderSystemsAndRules('character', charLabel(persona))}
                                <div className="et-home-deploy-actions">
                                    <GhostButton type="button" onClick={() => setStep(1)}>Back</GhostButton>
                                    <PrimaryButton type="button" onClick={() => setStep(3)}>Next</PrimaryButton>
                                </div>
                            </section>
                        ) : step === 3 ? (
                            <section className="et-home-deploy-section">
                                {renderPersonaScenarioFields('et-deploy-starting-scenario')}
                                <div className="et-home-deploy-actions">
                                    <GhostButton type="button" onClick={goPersonaBackFromScenario}>Back</GhostButton>
                                    {isCasual ? (
                                        <PrimaryButton
                                            type="button"
                                            disabled={!hasPlayerName}
                                            onClick={() => startCharacterSession(`${charLabel(persona)} — chat`)}
                                        >
                                            Talk now
                                        </PrimaryButton>
                                    ) : (
                                        <PrimaryButton type="button" onClick={() => setStep(4)}>Next</PrimaryButton>
                                    )}
                                </div>
                            </section>
                        ) : (
                            <section className="et-home-deploy-section">
                                <label className="et-home-deploy-subhead" htmlFor="et-deploy-dm-name">
                                    Chat name
                                </label>
                                <input
                                    id="et-deploy-dm-name"
                                    type="text"
                                    className="et-home-deploy-search et-home-deploy-scene-input"
                                    value={dmName}
                                    onChange={(e) => setDmName(e.target.value)}
                                    placeholder={`e.g. ${charLabel(persona) || 'Maki'} — late night`}
                                />
                                <div className="et-home-deploy-review">
                                    <p><strong>You:</strong> {trimmedPlayerName}</p>
                                    <p>
                                        <strong>Location:</strong> {locationSummary}
                                    </p>
                                    <p>
                                        <strong>Starting scenario:</strong>{' '}
                                        {scenarioSummary.slice(0, 280)}{scenarioSummary.length > 280 ? '…' : ''}
                                    </p>
                                </div>
                                <div className="et-home-deploy-actions">
                                    <GhostButton type="button" onClick={() => setStep(3)}>Back</GhostButton>
                                    <PrimaryButton
                                        type="button"
                                        disabled={!hasPlayerName || !hasDmName}
                                        onClick={startCharacterSession}
                                    >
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
