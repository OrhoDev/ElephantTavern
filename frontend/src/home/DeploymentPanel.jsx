import './home.css';
import { useEffect, useMemo, useState } from 'react';
import GhostButton from '../components/ui/GhostButton';
import HomeCardButton from '../components/ui/HomeCardButton';
import PrimaryButton from '../components/ui/PrimaryButton';
import ModalCloseButton from '../components/ui/ModalCloseButton';
import LibraryRulesSection from '../components/library/LibraryRulesSection';
import { useNarrowLayout } from '../hooks/useNarrowLayout';
import { resolvePortraitUrl } from '../utils/portraitUrl';
import { normalizeStartingScenarios } from '../studio/utils/startingScenarios';
import {
    PROFILE_ADAPTIVE,
    systemsForProfile,
    systemsDifferFromDefault,
    DM_SYSTEMS,
} from '../utils/playProfile';
import {
    CHRONO_DOW_FULL,
    atmosphereFieldsFromDeploy,
    clockMinutesFromTimeInput,
    timeInputFromClockMinutes,
} from '../utils/chronoBand';
import { defaultSceneForWorld, loadDeployPrefs, saveDeployPrefs } from '../utils/deployPrefs';
import { isValidPlayerLabel, loadTalkPrefs, persistTalkLaunch } from '../utils/talkPrefs';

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

function portraitUrlFor(entry, apiBase, worldId) {
    return resolvePortraitUrl(entry?.portrait, apiBase, worldId || entry?.world_id || '');
}

function charLabel(entry) {
    return String(entry?.name || entry?.char_key || entry?.char_id || '').trim();
}

function catalogCharacterMatches(entry, needle) {
    const n = String(needle || '').trim().toLowerCase();
    if (!n) return false;
    return [entry?.char_key, entry?.char_id, entry?.name]
        .map((x) => String(x || '').trim().toLowerCase())
        .filter(Boolean)
        .includes(n);
}

function resolveScenarioCast(wanted, catalogChars, excludeKey) {
    const needles = Array.isArray(wanted) ? wanted : [];
    if (!needles.length) return null;
    const exclude = String(excludeKey || '').trim().toLowerCase();
    const matched = [];
    const seen = new Set();
    needles.forEach((needle) => {
        const found = (catalogChars || []).find((c) => {
            const key = String(c.char_key || c.char_id || '').trim().toLowerCase();
            const id = key || charLabel(c).toLowerCase();
            if (exclude && key === exclude) return false;
            if (seen.has(id)) return false;
            return catalogCharacterMatches(c, needle);
        });
        if (!found) return;
        const id = String(found.char_key || found.char_id || charLabel(found)).toLowerCase();
        seen.add(id);
        matched.push(found);
    });
    return matched;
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
    const narrow = useNarrowLayout();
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
    const [chaptersEnabled, setChaptersEnabled] = useState(true);
    const [location, setLocation] = useState('');
    const [locationQuery, setLocationQuery] = useState('');
    const [selectedStructuredLocation, setSelectedStructuredLocation] = useState('');
    const [startingScenario, setStartingScenario] = useState('');
    const [dmName, setDmName] = useState('');
    const [selectedScenarioKey, setSelectedScenarioKey] = useState('custom');
    const [characterScenarios, setCharacterScenarios] = useState([]);
    const [scenariosLoading, setScenariosLoading] = useState(false);
    const [systems, setSystems] = useState(() => systemsForProfile(PROFILE_ADAPTIVE));
    const [showAdvanced, setShowAdvanced] = useState(false);
    const [inlinePersonaName, setInlinePersonaName] = useState('');
    const [personaCreateBusy, setPersonaCreateBusy] = useState(false);
    const [personaCreateError, setPersonaCreateError] = useState('');
    const [startStoryDay, setStartStoryDay] = useState(1);
    const [startWeekday, setStartWeekday] = useState(0);
    const [startTimeInput, setStartTimeInput] = useState('09:00');
    const [startWeather, setStartWeather] = useState('');
    const [startTemp, setStartTemp] = useState('');
    const [authorNote, setAuthorNote] = useState('');

    const applyAtmosphereFromDeployPrefs = (prefs) => {
        const p = prefs && typeof prefs === 'object' ? prefs : {};
        const dayN = parseInt(p.startStoryDay, 10);
        setStartStoryDay(Number.isFinite(dayN) && dayN >= 1 ? dayN : 1);
        const wd = parseInt(p.startWeekday, 10);
        setStartWeekday(Number.isFinite(wd) ? ((wd % 7) + 7) % 7 : 0);
        const clock = parseInt(p.startClockMinutes, 10);
        setStartTimeInput(
            timeInputFromClockMinutes(Number.isFinite(clock) ? clock : 9 * 60),
        );
        setStartWeather(String(p.weather || '').trim());
        setStartTemp(String(p.temp || '').trim());
    };

    const atmosphereLaunchFields = () => atmosphereFieldsFromDeploy({
        startStoryDay,
        startWeekday,
        startClockMinutes: clockMinutesFromTimeInput(startTimeInput) ?? 9 * 60,
        weather: startWeather,
        temp: startTemp,
    });

    const atmosphereDeployPrefsPatch = () => ({
        startStoryDay: Math.max(1, parseInt(String(startStoryDay), 10) || 1),
        startWeekday: ((parseInt(String(startWeekday), 10) || 0) % 7 + 7) % 7,
        startClockMinutes: clockMinutesFromTimeInput(startTimeInput) ?? 9 * 60,
        weather: String(startWeather || '').trim(),
        temp: String(startTemp || '').trim(),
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
        setDmName(
            mode === 'persona'
                ? charLabel(persona)
                : mode === 'world'
                    ? String(world?.display_name || world?.id || '').trim()
                    : '',
        );
        setSelectedScenarioKey('custom');
        setCharacterScenarios([]);
        setShowAdvanced(false);
        setSystems(systemsForProfile(PROFILE_ADAPTIVE, { characterDm: mode === 'persona' }));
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
            .slice()
            .sort((a, b) => charLabel(a).localeCompare(charLabel(b), undefined, { sensitivity: 'base' }));
    }, [catalog?.personas, world?.id]);

    const libraryPersonas = useMemo(() => {
        const fromCatalog = catalog?.library_personas;
        const rows = Array.isArray(fromCatalog) && fromCatalog.length
            ? fromCatalog
            : (personaOptions || []).map((p) => ({
                char_id: p.char_id,
                char_key: p.char_id,
                name: p.name,
                portrait: p.portrait_url || p.portrait,
                world_id: 'standalone',
                type: 'persona',
            }));
        return [...rows].sort((a, b) => charLabel(a).localeCompare(charLabel(b), undefined, { sensitivity: 'base' }));
    }, [catalog?.library_personas, personaOptions]);

    const filteredPc = useMemo(() => {
        const q = pcQuery.trim().toLowerCase();
        if (!q) return allCharsInWorld;
        return allCharsInWorld.filter((c) => charLabel(c).toLowerCase().includes(q));
    }, [allCharsInWorld, pcQuery]);

    useEffect(() => {
        if (mode !== 'world' || !world?.id) return;
        const prefs = loadDeployPrefs(world.id);
        const source = prefs.pcSource || 'persona';

        // Persona (who you play) is sticky. Starting NPCs are not — restoring them
        // made every Deploy feel like a leftover cast instead of a fresh setup.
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

        setSelectedNpcs([]);
        const nextScene = defaultSceneForWorld(world, prefs);
        setScene(nextScene);
        // Restore a saved scene that names a real location as a list selection, so it
        // does not reappear as free text in the "somewhere else" box.
        const knownLocations = Array.isArray(world?.locations) ? world.locations : [];
        const match = knownLocations.find(
            (row) => String(row?.name || '').trim().toLowerCase() === nextScene.trim().toLowerCase(),
        );
        setSelectedStructuredLocation(match ? String(match.name).trim() : '');

        setSelectedScenarioKey('custom');
        setStartingScenario('');
        applyAtmosphereFromDeployPrefs(prefs);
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

    const characterDmSourceWorldId = useMemo(() => {
        const wid = String(persona?.world_id || '').trim().toLowerCase();
        return wid || 'standalone';
    }, [persona?.world_id]);

    useEffect(() => {
        if (mode !== 'persona') return;
        applyAtmosphereFromDeployPrefs(loadDeployPrefs(characterDmSourceWorldId));
    }, [mode, characterDmSourceWorldId]);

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

    const applyScenarioDeployFields = (preset) => {
        if (!preset || typeof preset !== 'object') return;
        // Location can apply immediately for preview. Scenario cast is merged with
        // the user's Starting characters picks only when the session actually starts.
        if (Object.prototype.hasOwnProperty.call(preset, 'location')) {
            const loc = String(preset.location || '').trim();
            if (loc) {
                const match = structuredLocations.find(
                    (row) => row.name.toLowerCase() === loc.toLowerCase(),
                );
                if (match) {
                    setSelectedStructuredLocation(match.name);
                    if (mode === 'world') setScene(match.name);
                    else setLocation(match.name);
                } else {
                    // Free-text / Somewhere else: clear structured pick, then set text.
                    setSelectedStructuredLocation('');
                    if (mode === 'world') setScene(loc);
                    else setLocation(loc);
                }
            }
        }
    };

    const selectScenarioKey = (key) => {
        setSelectedScenarioKey(key);
        if (key === 'custom') return;
        const preset = (activeScenarioPresets || [])[Number(key)];
        if (preset) applyScenarioDeployFields(preset);
    };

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
        setStartingScenario('');
        setSelectedScenarioKey('custom');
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

    // A phone shows one column at a time, so the desktop's side-by-side "who you are"
    // and "who is in the scene" become their own steps rather than one tall screen.
    const worldSceneStep = narrow ? 3 : 2;
    const worldSessionStep = worldSceneStep + 1;
    const worldStepTotal = worldSessionStep;
    const worldDisplayStep = mode === 'world' ? Math.min(step, worldStepTotal) : step;
    const worldStepLabel = narrow ? ['You', 'Cast', 'Scene', 'Session'][worldDisplayStep - 1] : '';
    const personaStepTotal = 3;
    const personaDisplayStep = mode === 'persona' ? Math.min(step, personaStepTotal) : step;

    const goWorldNextFromYou = () => {
        setStep((s) => Math.min(s + 1, worldSceneStep));
    };

    const goWorldBackFromLocation = () => {
        setStep(worldSceneStep - 1);
    };

    const goPersonaNext = () => {
        setStep((s) => Math.min(s + 1, personaStepTotal));
    };

    const goPersonaBack = () => {
        setStep((s) => Math.max(1, s - 1));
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
            npcKeys: [],
            startingScenario: '',
            startingScenarioKey: 'custom',
            ...patch,
        });
    };

    const trimmedPlayerName = String(playerName || '').trim();
    const hasPlayerName = trimmedPlayerName.length > 0;

    useEffect(() => {
        if (mode !== 'persona') return;
        const prefs = loadTalkPrefs();
        const pid = String(prefs.personaId || '').trim();
        if (pid) setSelectedPersonaId(pid);
        if (isValidPlayerLabel(prefs.playerName)) setPlayerName(String(prefs.playerName).trim());
    }, [mode]);

    useEffect(() => {
        if (mode !== 'persona') return;
        const nm = String(selectedPersona?.name || '').trim();
        if (nm && isValidPlayerLabel(nm)) setPlayerName(nm);
    }, [mode, selectedPersona?.char_id, selectedPersona?.name]);

    const startWorldSession = () => {
        const wid = String(world?.id || '').toLowerCase();
        const pcExcludeKey = pcSource === 'world_character' && selectedPc
            ? String(selectedPc.char_key || selectedPc.name || '').toLowerCase()
            : String(selectedPersona?.char_id || selectedPersona?.char_key || '').toLowerCase();
        const userNpcKeys = selectedNpcs
            .map((c) => String(c.char_key || c.name || '').toLowerCase())
            .filter(Boolean);
        let scenarioNpcKeys = [];
        if (selectedScenarioKey !== 'custom') {
            const preset = (activeScenarioPresets || [])[Number(selectedScenarioKey)];
            const names = Array.isArray(preset?.characters) ? preset.characters : [];
            const resolved = resolveScenarioCast(names, allCharsInWorld, pcExcludeKey);
            if (resolved?.length) {
                scenarioNpcKeys = resolved
                    .map((c) => String(c.char_key || c.name || '').toLowerCase())
                    .filter(Boolean);
            }
        }
        // User Starting characters + scenario cast, de-duped. Scenario select must not
        // wipe earlier picks; both lists are combined only when Play runs.
        const npcKeys = [...new Set([...userNpcKeys, ...scenarioNpcKeys])];
        const scenarioText = effectiveScenario;
        const sceneText = (selectedStructuredLocation || scene).trim() || 'Open scene';
        const scenarioPatch = {
            scene: sceneText,
        };

        if (pcSource === 'world_character' && selectedPc) {
            const pcKey = String(selectedPc.char_key || selectedPc.name || '').toLowerCase();
            persistWorldDeployPrefs({
                pcSource: 'world_character',
                shellKey: pcKey,
                personaId: null,
                ...scenarioPatch,
                ...atmosphereDeployPrefsPatch(),
            });
            onLaunchInit({
                world: wid,
                user_character: pcKey,
                characters: [...new Set([pcKey, ...npcKeys].filter((k) => k !== pcKey))],
                scene: sceneText,
                ...atmosphereLaunchFields(),
                ...(chaptersEnabled
                    ? {
                        chapters_enabled: true,
                        ...(chapterName.trim() ? { start_chapter_name: chapterName.trim() } : {}),
                    }
                    : { chapters_enabled: false }),
                ...(scenarioText ? { starting_scenario: scenarioText } : {}),
                ...(authorNote.trim() ? { author_note: authorNote.trim() } : {}),
                ...(dmName.trim() ? { session_label: dmName.trim() } : {}),
                use_inventory: Boolean(systems.inventory),
                systems,
                play_profile: PROFILE_ADAPTIVE,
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
            ...atmosphereDeployPrefsPatch(),
        });
        onLaunchInit({
            world: wid,
            user_character: personaKey,
            characters: [...new Set([personaKey, ...npcKeys].filter(Boolean))],
            persona_id: personaKey,
            scene: sceneText,
            ...atmosphereLaunchFields(),
            ...(chaptersEnabled
                ? {
                    chapters_enabled: true,
                    ...(chapterName.trim() ? { start_chapter_name: chapterName.trim() } : {}),
                }
                : { chapters_enabled: false }),
            ...(scenarioText ? { starting_scenario: scenarioText } : {}),
            ...(authorNote.trim() ? { author_note: authorNote.trim() } : {}),
            ...(dmName.trim() ? { session_label: dmName.trim() } : {}),
            use_inventory: Boolean(systems.inventory),
            systems,
            play_profile: PROFILE_ADAPTIVE,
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
        if (!targetKey || !hasPlayerName || !isValidPlayerLabel(trimmedPlayerName)) return;
        const playerKey = selectedPersonaKey || slugifyPersonaName(trimmedPlayerName);
        if (!playerKey || ['you', 'player'].includes(playerKey)) return;
        const locationText = (selectedStructuredLocation || location).trim() || 'Open scene';
        const scenarioText = effectiveScenario;
        const label = String(dmLabelOverride || dmName.trim() || `${charLabel(persona)}, chat`).trim();
        const dmSystems = { ...DM_SYSTEMS, ...systems, encounters: false };
        const overrides = {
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
            ...(authorNote.trim() ? { author_note: authorNote.trim() } : {}),
            session_label: label,
            use_inventory: Boolean(dmSystems.inventory),
            systems: dmSystems,
            play_profile: PROFILE_ADAPTIVE,
            skipRosterCheck: true,
            ...atmosphereLaunchFields(),
        };
        saveDeployPrefs(sourceWorldId, atmosphereDeployPrefsPatch());
        persistTalkLaunch(overrides);
        onLaunchInit(overrides);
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
            systems,
                    play_profile: PROFILE_ADAPTIVE,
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
            if (next.analyst_strict) {
                next.analyst = true;
                next.analyst_fast_path = false;
            }
            if (key === 'analyst' && !next.analyst) {
                next.analyst_strict = false;
                next.analyst_fast_path = false;
            }
            if (key === 'analyst_fast_path' && next.analyst_fast_path) {
                next.analyst_strict = false;
            }
            if (key === 'inventory' && !next.inventory) {
                next.inventory_emergent = false;
            }
            return next;
        });
    };

    const resetSystems = () => {
        setSystems(systemsForProfile(PROFILE_ADAPTIVE, { characterDm: mode === 'persona' }));
    };

    const renderSearchSlot = (input, { reserveEmpty = false } = {}) => {
        if (!input && !reserveEmpty) return null;
        return (
            <div className={`et-home-deploy-search-slot${input ? '' : ' is-empty'}`}>
                {input || <span className="et-home-deploy-search-slot__spacer" aria-hidden />}
            </div>
        );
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
                <>
                {renderSearchSlot(
                    showLocationSearch ? (
                        <input
                            type="text"
                            className="et-home-deploy-search"
                            placeholder="Search…"
                            value={locationQuery}
                            onChange={(e) => setLocationQuery(e.target.value)}
                            aria-label="Search locations"
                        />
                    ) : null,
                )}
                <div className="et-home-deploy-list-scroll et-home-deploy-list-scroll--npc">
                    <div className="et-home-deploy-npc-list">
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
                                    <span className={`et-home-deploy-mark ${active ? 'is-on' : ''}`} aria-hidden />
                                </GhostButton>
                            );
                        })}
                        <GhostButton
                            type="button"
                            className={`et-home-deploy-loc-row ${isCustom ? 'is-selected' : ''}`}
                            onMouseDown={(e) => e.preventDefault()}
                            onClick={() => {
                                if (selectedStructuredLocation) {
                                    setSelectedStructuredLocation('');
                                    onValueChange('');
                                }
                            }}
                        >
                            <span className="et-home-deploy-loc-text">
                                <span className="et-home-deploy-npc-name">Somewhere else…</span>
                            </span>
                            <span className={`et-home-deploy-mark ${isCustom ? 'is-on' : ''}`} aria-hidden />
                        </GhostButton>
                    </div>
                </div>
                </>
            ) : null}
            {isCustom ? (
                <input
                    key={`deploy-custom-loc-${textInputId}`}
                    id={textInputId}
                    type="text"
                    className="et-home-deploy-search et-home-deploy-scene-input et-home-deploy-custom-loc"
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
        placeholder = 'This opening is shown as the starting message…',
    }) => (
        <>
            <h4 className="et-home-deploy-subhead">Scenario</h4>
            {loading ? (
                <p className="et-home-deploy-hint">Loading scenarios…</p>
            ) : null}
            {presets.length ? renderSearchSlot(null, { reserveEmpty: showLocationSearch }) : null}
            {presets.length ? (
                <div className="et-home-deploy-list-scroll et-home-deploy-list-scroll--npc">
                    <div className="et-home-deploy-list">
                        {presets.map((preset, i) => {
                            const key = String(i);
                            const active = selectedScenarioKey === key;
                            const cast = Array.isArray(preset.characters) ? preset.characters.filter(Boolean) : [];
                            const loc = String(preset.location || '').trim();
                            return (
                                <GhostButton
                                    key={key}
                                    type="button"
                                    className={`et-home-deploy-row ${active ? 'is-selected' : ''}`}
                                    onMouseDown={(e) => e.preventDefault()}
                                    onClick={() => selectScenarioKey(key)}
                                >
                                    <span className="et-home-deploy-row__main">{preset.title}</span>
                                    <span className="et-home-deploy-row__sub et-home-deploy-row__opening">{preset.scenario}</span>
                                    {loc ? (
                                        <span className="et-home-deploy-row__meta">Location: {loc}</span>
                                    ) : null}
                                    {cast.length ? (
                                        <span className="et-home-deploy-row__meta">Characters: {cast.join(', ')}</span>
                                    ) : null}
                                </GhostButton>
                            );
                        })}
                        <GhostButton
                            type="button"
                            className={`et-home-deploy-row ${selectedScenarioKey === 'custom' ? 'is-selected' : ''}`}
                            onMouseDown={(e) => e.preventDefault()}
                            onClick={() => selectScenarioKey('custom')}
                        >
                            <span className="et-home-deploy-row__main">Write my own</span>
                        </GhostButton>
                    </div>
                </div>
            ) : null}
            {selectedScenarioKey === 'custom' || !presets.length ? (
                <textarea
                    id={fieldId}
                    className="et-home-deploy-search et-home-deploy-scene-input et-home-deploy-scenario-textarea"
                    rows={2}
                    value={startingScenario}
                    onChange={(e) => setStartingScenario(e.target.value)}
                    placeholder={placeholder}
                    aria-label="Scenario"
                />
            ) : null}
        </>
    );

    const renderStartingWorldFields = () => (
        <div className="et-home-deploy-meta-field et-home-deploy-meta-field--span2">
            <span className="et-home-deploy-subhead">Starting world</span>
            <div className="et-home-deploy-atmosphere-row">
                <label className="et-home-deploy-atmosphere-cell">
                    <span className="et-home-deploy-hint">This scene</span>
                    <select
                        className="et-home-deploy-search"
                        value={startWeekday}
                        onChange={(e) => setStartWeekday(parseInt(e.target.value, 10) || 0)}
                        aria-label="Starting weekday"
                    >
                        {CHRONO_DOW_FULL.map((name, i) => (
                            <option key={name} value={i}>{name}</option>
                        ))}
                    </select>
                </label>
                <label className="et-home-deploy-atmosphere-cell">
                    <span className="et-home-deploy-hint">Story day</span>
                    <input
                        type="number"
                        min={1}
                        className="et-home-deploy-search"
                        value={startStoryDay}
                        onChange={(e) => setStartStoryDay(e.target.value)}
                        aria-label="Story day"
                    />
                </label>
                <label className="et-home-deploy-atmosphere-cell">
                    <span className="et-home-deploy-hint">Time</span>
                    <input
                        type="time"
                        className="et-home-deploy-search et-home-deploy-time-input"
                        value={startTimeInput}
                        onChange={(e) => setStartTimeInput(e.target.value)}
                        aria-label="Starting time of day"
                    />
                </label>
                <label className="et-home-deploy-atmosphere-cell">
                    <span className="et-home-deploy-hint">Weather</span>
                    <input
                        type="text"
                        className="et-home-deploy-search"
                        value={startWeather}
                        onChange={(e) => setStartWeather(e.target.value)}
                        placeholder="e.g. overcast"
                        aria-label="Weather"
                    />
                </label>
                <label className="et-home-deploy-atmosphere-cell">
                    <span className="et-home-deploy-hint">Temperature</span>
                    <input
                        type="text"
                        className="et-home-deploy-search"
                        value={startTemp}
                        onChange={(e) => setStartTemp(e.target.value)}
                        placeholder="e.g. chilly"
                        aria-label="Temperature"
                    />
                </label>
            </div>
        </div>
    );

    const renderSessionFields = (chatInputId, chatPlaceholder, chapterInputId, noteInputId) => (
        <div className="et-home-deploy-meta-row">
            {renderChatNameField(chatInputId, chatPlaceholder)}
            {renderChapterRow(chapterInputId)}
            {renderAuthorNote(noteInputId)}
            {renderStartingWorldFields()}
        </div>
    );

    const renderChapterRow = (inputId) => (
        <div className="et-home-deploy-meta-field">
            <label className="et-home-deploy-subhead et-home-deploy-chapter-head">
                <input
                    type="checkbox"
                    checked={chaptersEnabled}
                    aria-label="Chapters"
                    onChange={(e) => {
                        const on = e.target.checked;
                        setChaptersEnabled(on);
                        if (!on) setChapterName('');
                    }}
                />
                <span>Chapters</span>
            </label>
            {chaptersEnabled ? (
                <input
                    id={inputId}
                    type="text"
                    className="et-home-deploy-search et-home-deploy-chapter-input"
                    value={chapterName}
                    onChange={(e) => setChapterName(e.target.value)}
                    placeholder="Chapter 1 title (optional)"
                    aria-label="Chapter title"
                />
            ) : null}
        </div>
    );

    const renderAuthorNote = (inputId) => (
        <div className="et-home-deploy-meta-field et-home-deploy-meta-field--wide">
            <label className="et-home-deploy-subhead" htmlFor={inputId}>
                Author&apos;s note
            </label>
            <textarea
                id={inputId}
                className="et-home-deploy-search et-home-deploy-note"
                value={authorNote}
                onChange={(e) => setAuthorNote(e.target.value)}
                placeholder="How this session should be played. Empty leaves it off."
                aria-label="Author's note"
                rows={3}
            />
        </div>
    );

    const renderChatNameField = (inputId, placeholder) => (
        <div className="et-home-deploy-meta-field">
            <label className="et-home-deploy-subhead" htmlFor={inputId}>
                Chat name
            </label>
            <input
                id={inputId}
                type="text"
                className="et-home-deploy-search et-home-deploy-scene-input"
                value={dmName}
                onChange={(e) => setDmName(e.target.value)}
                placeholder={placeholder}
            />
        </div>
    );

    const renderAdvanced = (scope, scopeKey, { alwaysOpen = false, worldId = '' } = {}) => {
        const characterDm = scope === 'character';
        const dirty = systemsDifferFromDefault(systems, { characterDm });
        const fields = (
            <>
                {dirty ? (
                    <GhostButton type="button" onClick={resetSystems}>
                        Reset to defaults
                    </GhostButton>
                ) : null}
                <div className="et-home-deploy-systems__grid">
                <label><input type="checkbox" checked={!!systems.inventory} onChange={() => toggleSystem('inventory')} /> Inventory</label>
                <label
                    title="Session-only props when Studio has no matching item (still catalog-first)."
                >
                    <input
                        type="checkbox"
                        checked={!!systems.inventory_emergent}
                        onChange={() => toggleSystem('inventory_emergent')}
                        disabled={!systems.inventory}
                    />
                    {' '}
                    Emergent items
                </label>
                <label><input type="checkbox" checked={!!systems.techniques} onChange={() => toggleSystem('techniques')} /> Techniques</label>
                <label><input type="checkbox" checked={!!systems.npc_intent} onChange={() => toggleSystem('npc_intent')} /> NPC intent</label>
                <label><input type="checkbox" checked={!!systems.rules_validation} onChange={() => toggleSystem('rules_validation')} /> Rules validation</label>
                <label><input type="checkbox" checked={!!systems.analyst} onChange={() => toggleSystem('analyst')} /> Analyst</label>
                    <label title="Wait for the database write before the turn unlocks. Slower, tighter.">
                        <input
                            type="checkbox"
                            checked={!!systems.analyst_strict}
                            onChange={() => toggleSystem('analyst_strict')}
                            disabled={!systems.analyst}
                        />
                        {' '}
                        Strict state commit
                    </label>
                    <label title="Opt-in: skip Analyst only for short, action-free turns">
                        <input
                            type="checkbox"
                            checked={!!systems.analyst_fast_path}
                            onChange={() => toggleSystem('analyst_fast_path')}
                            disabled={!systems.analyst || !!systems.analyst_strict}
                        />
                        {' '}
                        Analyst fast gate
                    </label>
                <label><input type="checkbox" checked={!!systems.memory} onChange={() => toggleSystem('memory')} /> Memory</label>
                <label title="After each scene, offer a few next lines. Extra model call. Not world state.">
                    <input type="checkbox" checked={!!systems.story_choices} onChange={() => toggleSystem('story_choices')} />
                    {' '}
                    Story choices
                </label>
                <label title="A quiet plan before narration. Extra model call. Not world state.">
                    <input type="checkbox" checked={!!systems.scene_plan} onChange={() => toggleSystem('scene_plan')} />
                    {' '}
                    Scene plan
                </label>
                <label title="Python facts and legal social tags. The narrator still picks the take, including ignore.">
                    <input type="checkbox" checked={!!systems.social_stage} onChange={() => toggleSystem('social_stage')} />
                    {' '}
                    Social stage
                </label>
                    {scope === 'world' ? (
                    <label title="Authored characters placed at a location join the scene when you arrive">
                        <input type="checkbox" checked={!!systems.encounters} onChange={() => toggleSystem('encounters')} />
                        {' '}
                        Encounters
                    </label>
                    ) : null}
                    {scope === 'world' && systems.encounters ? (
                        <>
                            <label className="et-home-deploy-systems__number" title="Cap how many authored locals may arrive per site change">
                                Max arrivals
                                <input
                                    type="number"
                                    min={0}
                                    className="et-home-deploy-search"
                                    value={systems.encounter_max_arrivals ?? 2}
                                    onChange={(e) => {
                                        const n = Math.max(0, parseInt(e.target.value, 10) || 0);
                                        setSystems((prev) => ({ ...prev, encounter_max_arrivals: n }));
                                    }}
                                />
                            </label>
                            <label className="et-home-deploy-systems__number" title="Turns before the same site can spawn again">
                                Encounter cooldown
                                <input
                                    type="number"
                                    min={0}
                                    className="et-home-deploy-search"
                                    value={systems.encounter_cooldown_turns ?? 8}
                                    onChange={(e) => {
                                        const n = Math.max(0, parseInt(e.target.value, 10) || 0);
                                        setSystems((prev) => ({ ...prev, encounter_cooldown_turns: n }));
                                    }}
                                />
                            </label>
                        </>
                    ) : null}
                <label><input type="checkbox" checked={!!systems.referenced_entities} onChange={() => toggleSystem('referenced_entities')} /> Referenced entities</label>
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
            </div>
            <div className="et-home-deploy-rules">
                <LibraryRulesSection
                    apiBase={apiBase}
                        title={scope === 'world' ? 'World' : 'Character'}
                    scope={scope}
                    scopeKey={scopeKey}
                    worldId={worldId || scopeKey}
                />
            </div>
        </>
    );
        if (alwaysOpen) {
            return (
                <div className="et-home-deploy-systems">
                    <h4 className="et-home-deploy-subhead">Systems</h4>
                    {fields}
                </div>
            );
        }
        return (
            <div className="et-home-deploy-advanced">
                <button
                    type="button"
                    className={`et-btn et-btn--sm et-home-deploy-advanced__toggle${dirty ? ' is-custom' : ''}`}
                    onClick={() => setShowAdvanced((v) => !v)}
                >
                    {showAdvanced ? 'Hide advanced' : 'Advanced'}
                    {dirty ? ', customized' : ''}
                </button>
                {showAdvanced ? fields : null}
            </div>
        );
    };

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
                    <div className="et-home-deploy-head__end">
                        <span className="et-home-deploy-step">
                            {mode === 'persona'
                                ? `${personaDisplayStep} / ${personaStepTotal}`
                                : `${worldStepLabel ? `${worldStepLabel}, ` : ''}${worldDisplayStep} / ${worldStepTotal}`}
                        </span>
                        <ModalCloseButton
                            onClick={onClose}
                            title="Close"
                            aria-label="Close deployment panel"
                        />
                    </div>
                </div>

                {mode === 'world' ? (
                    <div className="et-home-deploy-sections">
                        {step < worldSceneStep ? (
                            <section className="et-home-deploy-section">
                                <div className="et-home-deploy-split">
                                {narrow && step !== 1 ? null : (
                                <div className="et-home-deploy-col et-home-deploy-col--you">
                                        {/* Two lists for one either/or choice fills a phone screen;
                                            pcSource already decides, so let it pick the list too. */}
                                        {narrow ? (
                                            <div className="et-home-deploy-pcsource" role="tablist" aria-label="Who you play as">
                                                <button
                                                    type="button"
                                                    role="tab"
                                                    aria-selected={pcSource === 'persona'}
                                                    className={`et-home-deploy-pcsource__btn ${pcSource === 'persona' ? 'is-on' : ''}`}
                                                    onClick={() => setPcSource('persona')}
                                                >
                                                    Your persona
                                                </button>
                                                <button
                                                    type="button"
                                                    role="tab"
                                                    aria-selected={pcSource === 'world_character'}
                                                    className={`et-home-deploy-pcsource__btn ${pcSource === 'world_character' ? 'is-on' : ''}`}
                                                    onClick={() => setPcSource('world_character')}
                                                >
                                                    World character
                                                </button>
                                            </div>
                                        ) : null}
                                        {narrow && pcSource !== 'persona' ? null : (
                                        <>
                                        <h4 className="et-home-deploy-subhead">Choose your persona</h4>
                                        {renderSearchSlot(
                                            libraryPersonas.length > SEARCH_MIN_ROWS ? (
                                            <input
                                                type="text"
                                                className="et-home-deploy-search"
                                                placeholder="Search personas…"
                                                value={personaQuery}
                                                onChange={(e) => setPersonaQuery(e.target.value)}
                                            />
                                            ) : null,
                                        )}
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
                                                            <span className={`et-home-deploy-mark ${active ? 'is-on' : ''}`} />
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
                                        )}
                                        {narrow && pcSource !== 'world_character' ? null : (
                                        <>
                                        <h4 className="et-home-deploy-subhead">Play as a world character</h4>
                                        {renderSearchSlot(
                                            allCharsInWorld.length > SEARCH_MIN_ROWS ? (
                                <input
                                    type="text"
                                    className="et-home-deploy-search"
                                    placeholder="Search characters…"
                                    value={pcQuery}
                                    onChange={(e) => setPcQuery(e.target.value)}
                                />
                                            ) : null,
                                        )}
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
                                                    <span className={`et-home-deploy-mark ${active ? 'is-on' : ''}`} />
                                                </GhostButton>
                                            );
                                                }) : (
                                                    <p className="et-home-deploy-persona-hint">No characters yet.</p>
                                                )}
                                    </div>
                                </div>
                                </>
                                )}
                                </div>
                                )}
                                {narrow && step === 1 ? null : (
                                <div className="et-home-deploy-col et-home-deploy-col--cast">
                                <h4 className="et-home-deploy-subhead">NPCs in scene</h4>
                                {renderSearchSlot(
                                    filteredNpc.length > SEARCH_MIN_ROWS || npcQuery ? (
                                <input
                                    type="text"
                                    className="et-home-deploy-search"
                                    placeholder="Search NPCs…"
                                    value={npcQuery}
                                    onChange={(e) => setNpcQuery(e.target.value)}
                                />
                                    ) : null,
                                )}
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
                                                    <span className={`et-home-deploy-mark ${active ? 'is-on' : ''}`} />
                                                </GhostButton>
                                            );
                                        })}
                                    </div>
                                </div>
                                </div>
                                )}
                                </div>
                                <div className="et-home-deploy-actions">
                                    {step === 1 ? (
                                    <GhostButton type="button" onClick={onClose}>
                                        Cancel
                                    </GhostButton>
                                    ) : (
                                    <GhostButton type="button" onClick={() => setStep(1)}>
                                        Back
                                    </GhostButton>
                                    )}
                                    <GhostButton
                                        type="button"
                                        disabled={!canProceedWorld || personaCreateBusy}
                                        onClick={playWorldNowFromStep1}
                                    >
                                        Play now
                                    </GhostButton>
                                    <PrimaryButton
                                        type="button"
                                        disabled={!canProceedWorld || personaCreateBusy}
                                        onClick={goWorldNextFromYou}
                                    >
                                        Next
                                    </PrimaryButton>
                                </div>
                            </section>
                        ) : step === worldSceneStep ? (
                            <section className="et-home-deploy-section et-home-deploy-section--scene">
                                <div className="et-home-deploy-split">
                                    <div className="et-home-deploy-col">
                                        {renderScenarioFields({
                                            fieldId: 'et-deploy-world-scenario',
                                            presets: worldScenarioPresets,
                                        })}
                                    </div>
                                    <div className="et-home-deploy-col">
                                        {renderLocationFields({
                                            value: scene,
                                            onValueChange: setScene,
                                            textInputId: 'et-deploy-scene',
                                            placeholder: 'Where does it begin?',
                                        })}
                                    </div>
                                </div>
                                <div className="et-home-deploy-actions">
                                    <GhostButton type="button" onClick={goWorldBackFromLocation}>
                                        Back
                                    </GhostButton>
                                    <GhostButton
                                        type="button"
                                        disabled={!canProceedWorld}
                                        onClick={startWorldSession}
                                    >
                                        Play now
                                    </GhostButton>
                                    <PrimaryButton
                                        type="button"
                                        disabled={!canProceedWorld}
                                        onClick={() => setStep(worldSessionStep)}
                                    >
                                        Next
                                    </PrimaryButton>
                                </div>
                            </section>
                        ) : (
                            <section className="et-home-deploy-section et-home-deploy-section--scene">
                                {renderSessionFields(
                                    'et-deploy-world-chat-name',
                                    `e.g. ${world?.display_name || 'World'}, opening`,
                                    'et-deploy-world-chapter-name',
                                    'et-deploy-world-author-note',
                                )}
                                {renderAdvanced('world', String(world?.id || '').trim().toLowerCase(), {
                                    worldId: String(world?.id || '').trim().toLowerCase(),
                                })}
                                <div className="et-home-deploy-actions">
                                    <GhostButton type="button" onClick={() => setStep(worldSceneStep)}>
                                        Back
                                    </GhostButton>
                                    <PrimaryButton
                                        type="button"
                                        disabled={!canProceedWorld}
                                        onClick={startWorldSession}
                                    >
                                        Play
                                    </PrimaryButton>
                                </div>
                            </section>
                        )}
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
                                    <GhostButton
                                        type="button"
                                        disabled={!hasPlayerName || !isValidPlayerLabel(trimmedPlayerName)}
                                        onClick={() => startCharacterSession(`${charLabel(persona)}, chat`)}
                                    >
                                        Talk now
                                    </GhostButton>
                                    <PrimaryButton type="button" disabled={!hasPlayerName || !isValidPlayerLabel(trimmedPlayerName)} onClick={goPersonaNext}>
                                        Next
                                    </PrimaryButton>
                                </div>
                            </section>
                        ) : step === 2 ? (
                            <section className="et-home-deploy-section et-home-deploy-section--scene">
                                <div className="et-home-deploy-split">
                                    <div className="et-home-deploy-col">
                                        {renderScenarioFields({
                                            fieldId: 'et-deploy-starting-scenario',
                                            presets: characterScenarios,
                                            loading: scenariosLoading,
                                            placeholder: 'This opening is shown as the starting message…',
                                        })}
                                    </div>
                                    <div className="et-home-deploy-col">
                                        {renderLocationFields({
                                            value: location,
                                            onValueChange: setLocation,
                                            textInputId: 'et-deploy-location',
                                        })}
                                    </div>
                                </div>
                                <div className="et-home-deploy-actions">
                                    <GhostButton type="button" onClick={goPersonaBack}>Back</GhostButton>
                                    <GhostButton
                                        type="button"
                                        disabled={!hasPlayerName || !isValidPlayerLabel(trimmedPlayerName)}
                                        onClick={() => startCharacterSession()}
                                    >
                                        Talk now
                                    </GhostButton>
                                    <PrimaryButton
                                        type="button"
                                        disabled={!hasPlayerName || !isValidPlayerLabel(trimmedPlayerName)}
                                        onClick={goPersonaNext}
                                    >
                                        Next
                                    </PrimaryButton>
                                </div>
                            </section>
                        ) : (
                            <section className="et-home-deploy-section et-home-deploy-section--scene">
                                {renderSessionFields(
                                    'et-deploy-dm-name',
                                    `e.g. ${charLabel(persona) || 'Maki'}, late night`,
                                    'et-deploy-chapter-name',
                                    'et-deploy-author-note',
                                )}
                                {renderAdvanced('character', charLabel(persona), { worldId: 'standalone' })}
                                <div className="et-home-deploy-actions">
                                    <GhostButton type="button" onClick={goPersonaBack}>Back</GhostButton>
                                    <PrimaryButton
                                        type="button"
                                        disabled={!hasPlayerName || !isValidPlayerLabel(trimmedPlayerName)}
                                        onClick={() => startCharacterSession()}
                                    >
                                        Talk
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
