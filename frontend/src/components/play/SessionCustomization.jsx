import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react';
import CustomSelect from '../ui/CustomSelect';
import GhostButton from '../ui/GhostButton';
import WingSection from './WingSection';
import { useNotifications } from '../../context/NotificationContext';

import { describeApiError, errorFromResponseBody } from '../../utils/apiError';
import { API_BASE } from '../../utils/apiBase';
import { chapterNumberFromTurn, getChapterName } from '../../utils/chapterNames';
import { isHostBrowser } from '../../utils/pairToken';
import { loadTtsSettings } from '../../utils/speakNarration';
import { useSession } from '../../context/SessionProvider';
import SystemsToggleGrid from './SystemsToggleGrid';
import {
    ADAPTIVE_SYSTEMS,
    DM_SYSTEMS,
    supplementalSystemsPatch,
} from '../../utils/playProfile';

const TIME_PRESETS = [
    { label: 'Frozen (clock off)', value: 'off' },
    { label: 'No advance per turn', value: 'pause' },
    { label: '1 min / turn', value: '1' },
    { label: '5 min / turn', value: '5' },
    { label: '15 min / turn', value: '15' },
    { label: '30 min / turn', value: '30' },
    { label: '1 hour / turn', value: '60' },
    { label: 'Custom…', value: 'custom' },
];

const VERBOSITY_OPTIONS = [
    { label: 'Minimal', value: 'minimal' },
    { label: 'Brief', value: 'brief' },
    { label: 'Normal', value: 'normal' },
    { label: 'Rich', value: 'rich' },
    { label: 'Vivid', value: 'vivid' },
];

const CAST_OPTIONS = [
    { label: 'Minimal voices', value: 'minimal' },
    { label: 'Focused (1–2)', value: 'focused' },
    { label: 'Social (2–3)', value: 'social' },
    { label: 'Ensemble', value: 'ensemble' },
];

function timeModeFromPrefs(p) {
    if (!p?.chrono_enabled) return 'off';
    const mpt = Number(p.minutes_per_turn);
    if (mpt <= 0) return 'pause';
    const hit = TIME_PRESETS.find((x) => x.value === String(mpt));
    return hit ? String(mpt) : 'custom';
}

function timeModeFromPatch(patch) {
    if (!patch || typeof patch !== 'object') return null;
    if (!('chrono_enabled' in patch) && !('minutes_per_turn' in patch)) return null;
    if (patch.chrono_enabled === false) return 'off';
    const mpt = Number(patch.minutes_per_turn);
    if (!Number.isFinite(mpt) || mpt <= 0) return 'pause';
    const hit = TIME_PRESETS.find((x) => x.value === String(mpt));
    return hit ? String(mpt) : 'custom';
}

export default function SessionCustomization({
    scene = '',
    chronoState = null,
    sessionPrefs = null,
    turnCount = 0,
    onSceneChange,
    onSceneDisplayChange,
    onChronoChange,
    onSessionPrefsChange,
    playBackgroundDataUrl = '',
    setPlayBackgroundDataUrl,
    characters = [],
    phoneLookOnly = false,
}) {
    const { notify } = useNotifications();
    const { setSessionSystems, setUseInventory } = useSession();
    const [prefs, setPrefs] = useState(null);
    const [systems, setSystems] = useState(() => ({ ...ADAPTIVE_SYSTEMS }));
    const [characterDm, setCharacterDm] = useState(false);
    const [timeMode, setTimeMode] = useState('pause');
    const [customMinutes, setCustomMinutes] = useState('0');
    const [sceneDraft, setSceneDraft] = useState(scene || '');
    const [authorNoteDraft, setAuthorNoteDraft] = useState('');
    const [chapterTurnsDraft, setChapterTurnsDraft] = useState(20);
    const [chapterNameDraft, setChapterNameDraft] = useState('');
    const [weatherDraft, setWeatherDraft] = useState('');
    const [tempDraft, setTempDraft] = useState('');
    const [offscreenTurns, setOffscreenTurns] = useState('12');
    const [neutralBelow, setNeutralBelow] = useState('0.35');
    const [hpColorDraft, setHpColorDraft] = useState('#e05252');
    const [energyColorDraft, setEnergyColorDraft] = useState('#5b8af5');
    const debounceRef = useRef(null);
    const pendingPatchRef = useRef(null);
    const sceneBaselineRef = useRef(scene || '');
    const serverRef = useRef({
        scene: scene || '',
        prefs: null,
        sessionPrefs: sessionPrefs || null,
    });
    const bgFileRef = useRef(null);
    const onSceneChangeRef = useRef(onSceneChange);
    const onSceneDisplayChangeRef = useRef(onSceneDisplayChange);
    const onChronoChangeRef = useRef(onChronoChange);
    const onSessionPrefsChangeRef = useRef(onSessionPrefsChange);
    useLayoutEffect(() => {
        onSceneChangeRef.current = onSceneChange;
        onSceneDisplayChangeRef.current = onSceneDisplayChange;
        onChronoChangeRef.current = onChronoChange;
        onSessionPrefsChangeRef.current = onSessionPrefsChange;
    });
    const hasFetchedRef = useRef(false);
    const prefsLoadedRef = useRef(false);
    const prefsLoadGenRef = useRef(0);
    const [prefsLoaded, setPrefsLoaded] = useState(false);
    const [prefsLoadError, setPrefsLoadError] = useState('');

    useEffect(() => {
        serverRef.current.prefs = prefs;
    }, [prefs]);

    useEffect(() => {
        serverRef.current.sessionPrefs = sessionPrefs || null;
    }, [sessionPrefs]);

    const applySystemsFromResponse = useCallback((d) => {
        const next = d?.systems || d?.prefs?.systems;
        if (!next || typeof next !== 'object') return;
        const dm = Boolean(d?.prefs?.character_dm);
        if (typeof d?.prefs?.character_dm === 'boolean') setCharacterDm(dm);
        const base = dm ? DM_SYSTEMS : ADAPTIVE_SYSTEMS;
        const merged = { ...base, ...next };
        setSystems(merged);
        setSessionSystems?.(merged);
        if (typeof next.inventory === 'boolean') setUseInventory?.(next.inventory);
    }, [setSessionSystems, setUseInventory]);

    const loadPrefs = useCallback(() => {
        const gen = ++prefsLoadGenRef.current;
        return fetch(`${API_BASE}/api/session/play_prefs`)
            .then(async (r) => {
                const d = await r.json().catch(() => ({}));
                if (gen !== prefsLoadGenRef.current) return;
                if (!r.ok || !d.prefs || typeof d.prefs !== 'object') {
                    const msg = errorFromResponseBody(d, r.status) || 'Could not load play settings';
                    setPrefsLoadError(msg);
                    notify(msg, 'error');
                    return;
                }
                setPrefsLoadError('');
                prefsLoadedRef.current = true;
                setPrefsLoaded(true);
                if (d.prefs) {
                    setPrefs(d.prefs);
                    setCharacterDm(Boolean(d.prefs.character_dm));
                    serverRef.current.prefs = d.prefs;
                    const nextScene = d.prefs.scene || scene || '';
                    serverRef.current.scene = nextScene;
                    setSceneDraft((current) => {
                        if (current !== sceneBaselineRef.current && current !== nextScene) return current;
                        sceneBaselineRef.current = nextScene;
                        return nextScene;
                    });
                    const mode = timeModeFromPrefs(d.prefs);
                    setTimeMode(mode);
                    if (mode === 'custom') setCustomMinutes(String(d.prefs.minutes_per_turn ?? 0));
                    setOffscreenTurns(String(d.prefs.offscreen_every_turns ?? 12));
                    setNeutralBelow(String(d.prefs.relation_neutral_below ?? 0.35));
                    onSceneChangeRef.current?.(d.prefs.scene || '');
                    onSceneDisplayChangeRef.current?.(
                        d.prefs.scene_display || d.prefs.scene || '',
                    );
                    onChronoChangeRef.current?.(d.chrono || chronoState);
                    if (d.session_prefs) serverRef.current.sessionPrefs = d.session_prefs;
                    onSessionPrefsChangeRef.current?.(d.session_prefs || d.prefs);
                }
                applySystemsFromResponse(d);
            })
            .catch((err) => {
                if (gen !== prefsLoadGenRef.current) return;
                const msg = describeApiError(err, 'Could not load play settings');
                setPrefsLoadError(msg);
                notify(msg, 'error');
            });
    }, [scene, chronoState, applySystemsFromResponse, notify]);

    useEffect(() => {
        if (hasFetchedRef.current) return;
        hasFetchedRef.current = true;
        loadPrefs();
    }, [loadPrefs]);

    useEffect(() => {
        const next = scene || '';
        serverRef.current.scene = next;
        const pending = pendingPatchRef.current;
        if (pending && Object.prototype.hasOwnProperty.call(pending, 'scene')) return;
        setSceneDraft((current) => {
            const baseline = sceneBaselineRef.current;
            if (current !== baseline && current !== next) return current;
            sceneBaselineRef.current = next;
            return next;
        });
    }, [scene]);

    const commitPatch = useCallback((patch) => {
        if (!prefsLoadedRef.current) {
            notify('Play settings have not loaded', 'error');
            return Promise.resolve(false);
        }
        const revertPatch = () => {
            if (!patch || typeof patch !== 'object') return;
            const savedPrefs = serverRef.current.prefs;
            const savedSession = serverRef.current.sessionPrefs;
            if ('scene' in patch) {
                setSceneDraft((cur) => {
                    if (cur !== String(patch.scene ?? '')) return cur;
                    const latest = serverRef.current.scene || '';
                    sceneBaselineRef.current = latest;
                    return latest;
                });
            }
            if ('author_note' in patch) {
                const saved = String(savedPrefs?.author_note ?? savedSession?.author_note ?? '');
                setAuthorNoteDraft((cur) => (cur === String(patch.author_note ?? '') ? saved : cur));
            }
            if ('weather' in patch) {
                const saved = String(savedPrefs?.weather ?? savedSession?.weather ?? '');
                setWeatherDraft((cur) => (cur === String(patch.weather ?? '') ? saved : cur));
            }
            if ('temp' in patch) {
                const saved = String(savedPrefs?.temp ?? savedSession?.temp ?? '');
                setTempDraft((cur) => (cur === String(patch.temp ?? '') ? saved : cur));
            }
            if ('offscreen_every_turns' in patch) {
                setOffscreenTurns((cur) => (
                    String(cur) === String(patch.offscreen_every_turns)
                        ? String(savedPrefs?.offscreen_every_turns ?? 12)
                        : cur
                ));
            }
            if ('relation_neutral_below' in patch) {
                setNeutralBelow((cur) => (
                    String(cur) === String(patch.relation_neutral_below)
                        ? String(savedPrefs?.relation_neutral_below ?? 0.35)
                        : cur
                ));
            }
            if ('chapter_turns' in patch) {
                const saved = Number(savedSession?.chapter_turns ?? savedPrefs?.chapter_turns) || 20;
                setChapterTurnsDraft((cur) => (Number(cur) === Number(patch.chapter_turns) ? saved : cur));
            }
            if ('chapter_name' in patch) {
                const names = savedSession?.chapter_names ?? savedPrefs?.chapter_names ?? {};
                const num = Number(patch.chapter_number);
                const saved = getChapterName(names, Number.isFinite(num) ? num : 1);
                setChapterNameDraft((cur) => (cur === String(patch.chapter_name ?? '') ? saved : cur));
            }
            if ('hp_color' in patch) {
                const saved = String(savedPrefs?.hp_color ?? savedSession?.hp_color ?? '#e05252');
                setHpColorDraft((cur) => (cur === patch.hp_color ? saved : cur));
            }
            if ('energy_color' in patch) {
                const saved = String(savedPrefs?.energy_color ?? savedSession?.energy_color ?? '#5b8af5');
                setEnergyColorDraft((cur) => (cur === patch.energy_color ? saved : cur));
            }
            const attemptedMode = timeModeFromPatch(patch);
            if (attemptedMode && savedPrefs) {
                const savedMode = timeModeFromPrefs(savedPrefs);
                setTimeMode((cur) => (cur === attemptedMode ? savedMode : cur));
                if ('minutes_per_turn' in patch) {
                    setCustomMinutes((cur) => (
                        String(cur) === String(patch.minutes_per_turn)
                            ? String(savedPrefs?.minutes_per_turn ?? 0)
                            : cur
                    ));
                }
            }
            if (patch.systems && savedPrefs?.systems && typeof savedPrefs.systems === 'object') {
                applySystemsFromResponse({ prefs: savedPrefs, systems: savedPrefs.systems });
            }
        };

        const fail = (message) => {
            revertPatch();
            notify(message || 'Could not save', 'error');
            return false;
        };

        return fetch(`${API_BASE}/api/session/play_prefs`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(patch),
        })
            .then(async (r) => {
                const d = await r.json().catch(() => ({}));
                if (!r.ok || (d.status && d.status !== 'ok')) {
                    return fail(errorFromResponseBody(d, r.status) || 'Could not save');
                }
                if (d.prefs) {
                    serverRef.current.prefs = d.prefs;
                    setPrefs(d.prefs);
                    if (typeof d.prefs.character_dm === 'boolean') {
                        setCharacterDm(d.prefs.character_dm);
                    }
                }
                if (typeof d.scene === 'string') {
                    serverRef.current.scene = d.scene;
                    if (Object.prototype.hasOwnProperty.call(patch, 'scene')) {
                        const sent = String(patch.scene ?? '');
                        setSceneDraft((cur) => {
                            if (cur !== sent && cur !== d.scene) return cur;
                            sceneBaselineRef.current = d.scene;
                            return d.scene;
                        });
                    }
                    onSceneChangeRef.current?.(d.scene);
                }
                if (d.scene_display != null || d.prefs?.scene_display != null) {
                    onSceneDisplayChangeRef.current?.(
                        d.scene_display || d.prefs?.scene_display || d.scene || '',
                    );
                }
                if (d.chrono) onChronoChangeRef.current?.(d.chrono);
                if (d.session_prefs) {
                    serverRef.current.sessionPrefs = d.session_prefs;
                    onSessionPrefsChangeRef.current?.(d.session_prefs);
                }
                applySystemsFromResponse(d);
                return true;
            })
            .catch((err) => fail(describeApiError(err, 'Could not save')));
    }, [applySystemsFromResponse, notify]);

    const pushPatch = useCallback(
        (patch, { immediate = false } = {}) => {
            if (debounceRef.current) {
                window.clearTimeout(debounceRef.current);
                debounceRef.current = null;
            }
            const prev = pendingPatchRef.current;
            const nextPatch = (
                prev
                && Object.prototype.hasOwnProperty.call(prev, 'scene')
                && patch
                && !Object.prototype.hasOwnProperty.call(patch, 'scene')
            )
                ? { ...prev, ...patch }
                : patch;
            if (immediate) {
                pendingPatchRef.current = null;
                return commitPatch(nextPatch);
            }
            pendingPatchRef.current = nextPatch;
            return new Promise((resolve) => {
                debounceRef.current = window.setTimeout(() => {
                    debounceRef.current = null;
                    pendingPatchRef.current = null;
                    commitPatch(nextPatch).then(resolve);
                }, 350);
            });
        },
        [commitPatch],
    );

    const toggleLiveSystem = useCallback((key) => {
        setSystems((prev) => {
            const next = { ...prev, [key]: !prev[key] };
            if (next.analyst_strict) {
                next.analyst = true;
                next.analyst_fast_path = false;
            }
            if (key === 'analyst_fast_path' && next.analyst_fast_path) {
                next.analyst_strict = false;
            }
            if (key === 'inventory' && !next.inventory) {
                next.inventory_emergent = false;
            }
            if (characterDm) next.encounters = false;
            pushPatch({ systems: supplementalSystemsPatch(next) }, { immediate: true });
            return next;
        });
    }, [characterDm, pushPatch]);

    const applyTimeMode = (mode) => {
        setTimeMode(mode);
        if (mode === 'off') {
            pushPatch({ chrono_enabled: false, minutes_per_turn: 0 });
        } else if (mode === 'pause') {
            pushPatch({ chrono_enabled: true, minutes_per_turn: 0 });
        } else if (mode === 'custom') {
            // Minutes come from the custom field; this mode switch does not patch yet.
        } else {
            pushPatch({ chrono_enabled: true, minutes_per_turn: parseInt(mode, 10) || 0 });
        }
    };

    const p = prefs || {};
    const chaptersEnabled = Boolean(sessionPrefs?.chapters_enabled ?? p.chapters_enabled);
    const chapterSaved = Number(sessionPrefs?.chapter_turns ?? p.chapter_turns) || 20;
    const chapterNames = sessionPrefs?.chapter_names ?? p.chapter_names ?? {};
    const currentChapterNum = useMemo(
        () => chapterNumberFromTurn(turnCount, chapterSaved),
        [turnCount, chapterSaved],
    );
    const currentChapterNameSaved = getChapterName(chapterNames, currentChapterNum);
    const hpSaved = String(p.hp_color ?? sessionPrefs?.hp_color ?? '#e05252');
    const energySaved = String(p.energy_color ?? sessionPrefs?.energy_color ?? '#5b8af5');
    const customMinutesSaved = String(p.minutes_per_turn ?? customMinutes);

    useEffect(() => {
        setChapterTurnsDraft(chapterSaved);
    }, [chapterSaved]);

    useEffect(() => {
        setChapterNameDraft(currentChapterNameSaved);
    }, [currentChapterNum, currentChapterNameSaved]);

    useEffect(() => {
        setWeatherDraft(String(p.weather ?? sessionPrefs?.weather ?? ''));
        setTempDraft(String(p.temp ?? sessionPrefs?.temp ?? ''));
        setAuthorNoteDraft(String(p.author_note ?? sessionPrefs?.author_note ?? ''));
    }, [p.weather, p.temp, p.author_note, sessionPrefs?.weather, sessionPrefs?.temp, sessionPrefs?.author_note]);

    useEffect(() => {
        setHpColorDraft(hpSaved);
        setEnergyColorDraft(energySaved);
    }, [hpSaved, energySaved]);

    const atmosphereDirty =
        weatherDraft !== String(p.weather ?? sessionPrefs?.weather ?? '')
        || tempDraft !== String(p.temp ?? sessionPrefs?.temp ?? '');

    const chapterDirty = Number(chapterTurnsDraft) !== chapterSaved;

    const chapterNameDirty = chapterNameDraft !== currentChapterNameSaved;

    const customMinutesDirty =
        timeMode === 'custom'
        && String(customMinutes).trim() !== String(p.minutes_per_turn ?? customMinutesSaved).trim();

    const applyAtmosphere = async () => {
        const ok = await pushPatch({ weather: weatherDraft, temp: tempDraft }, { immediate: true });
        if (ok) notify('Atmosphere saved', 'success');
    };

    const applyChapterPacing = async () => {
        const n = Math.max(1, Math.min(500, parseInt(String(chapterTurnsDraft), 10) || 20));
        setChapterTurnsDraft(n);
        const ok = await pushPatch({ chapter_turns: n, chapters_enabled: true }, { immediate: true });
        if (ok) notify('Chapter pacing saved', 'success');
    };

    const applyChapterName = async () => {
        const ok = await pushPatch(
            {
                chapter_number: currentChapterNum,
                chapter_name: chapterNameDraft,
                chapters_enabled: true,
            },
            { immediate: true },
        );
        if (ok) notify('Chapter name saved', 'success');
    };

    const toggleChapters = (enabled) => {
        pushPatch({ chapters_enabled: Boolean(enabled) }, { immediate: true });
    };

    const applyCustomMinutes = async () => {
        const n = Math.max(0, parseInt(customMinutes, 10) || 0);
        const ok = await pushPatch({ chrono_enabled: true, minutes_per_turn: n }, { immediate: true });
        if (ok) notify('World time pace saved', 'success');
    };

    const setLiveSystemNumber = useCallback((key, n) => {
        setSystems((prev) => {
            const next = { ...prev, [key]: n };
            pushPatch({ systems: supplementalSystemsPatch(next) }, { immediate: true });
            return next;
        });
    }, [pushPatch]);

    const systemsSection = (
        <section className="wing-custom-section">
            <div className="hud-audio-label">Systems</div>
            <SystemsToggleGrid
                systems={systems}
                onToggle={toggleLiveSystem}
                showEncounters={!characterDm}
                onNumberChange={!characterDm ? setLiveSystemNumber : null}
            />
        </section>
    );

    const prefsLoadNotice = prefsLoadError ? (
        <div className="wing-custom-section" role="alert">
            <p className="wing-custom-hint">{prefsLoadError}</p>
            <GhostButton
                type="button"
                className="wing-custom-apply et-btn--sm"
                onClick={() => loadPrefs()}
            >
                Retry
            </GhostButton>
        </div>
    ) : null;

    if (phoneLookOnly) {
        return (
            <div className="wing-custom-stack wing-custom-stack--phone-look">
                {prefsLoadNotice}
                <fieldset disabled={!prefsLoaded} style={{ border: 'none', margin: 0, padding: 0, minWidth: 0 }}>
                {systemsSection}
                <section className="wing-custom-section">
                    <div className="hud-audio-label">Scene</div>
                    <input
                        className="wing-search wing-custom-input"
                        value={sceneDraft}
                        onChange={(e) => {
                            const v = e.target.value;
                            setSceneDraft(v);
                            pushPatch({ scene: v });
                        }}
                        placeholder="Location or scene title…"
                        aria-label="Scene name"
                    />
                </section>
                <section className="wing-custom-section">
                    <div className="hud-audio-label">World time</div>
                    <CustomSelect
                        value={timeMode}
                        onChange={(v) => applyTimeMode(v)}
                        options={TIME_PRESETS}
                    />
                    {timeMode === 'custom' ? (
                        <div className="wing-custom-row">
                            <input
                                type="number"
                                min={0}
                                max={1440}
                                className="wing-search wing-custom-input wing-custom-input--narrow"
                                value={customMinutes}
                                onChange={(e) => setCustomMinutes(e.target.value)}
                                aria-label="Minutes advanced per turn"
                            />
                            <GhostButton
                                type="button"
                                className="wing-custom-apply et-btn--sm"
                                onClick={applyCustomMinutes}
                                disabled={!customMinutesDirty}
                            >
                                Apply pace
                            </GhostButton>
                        </div>
                    ) : null}
                </section>
                <section className="wing-custom-section">
                    <div className="hud-audio-label">Off-screen beats</div>
                    <p className="wing-custom-hint">
                        People who are not with you can meet. A separate cheap model
                        writes one or two sentences about what they did. You only hear
                        it if you were there, or if someone who was there is with you.
                        That model is Settings → Models → Off-screen beats, not the
                        story model. A higher temperature there is on purpose, so the
                        lines vary. The default is every 12 of your turns. More often
                        than every 10 starts to feel like too much is happening.
                        When a day or more of story time passes, people and
                        factions who are elsewhere also get on with their goals.
                        Nobody finishes one without you. Storylines move at the
                        same time. Their pace is in Settings → Tuning.
                    </p>
                    <label className="wing-custom-check">
                        <input
                            type="checkbox"
                            checked={p.offscreen_enabled !== false}
                            onChange={(e) => pushPatch({ offscreen_enabled: e.target.checked })}
                        />
                        <span>Enabled</span>
                    </label>
                    <input
                        type="number"
                        min={1}
                        max={100}
                        className="wing-search wing-custom-input wing-custom-input--narrow"
                        value={offscreenTurns}
                        onChange={(e) => {
                            const v = e.target.value;
                            setOffscreenTurns(v);
                            const n = parseInt(v, 10);
                            if (Number.isFinite(n)) pushPatch({ offscreen_every_turns: n });
                        }}
                        aria-label="Turns between off-screen beats"
                    />
                </section>
                <section className="wing-custom-section">
                    <div className="hud-audio-label">Relationship labels</div>
                    <p className="wing-custom-hint">
                        A hostile tie, such as enemies or rivals, can be renamed
                        neutral once its strength is under this number. The default
                        is 0.35. Zero keeps those labels. One lets almost any
                        strength become neutral. A crush becoming lovers is not
                        limited by this number. The card you wrote stays as it was.
                        The session remembers the new word.
                    </p>
                    <input
                        type="number"
                        min={0}
                        max={1}
                        step={0.05}
                        className="wing-search wing-custom-input wing-custom-input--narrow"
                        value={neutralBelow}
                        onChange={(e) => {
                            const v = e.target.value;
                            setNeutralBelow(v);
                            const n = parseFloat(v);
                            if (Number.isFinite(n)) pushPatch({ relation_neutral_below: n });
                        }}
                        aria-label="Strength under which a hostile tie can become neutral"
                    />
                </section>
                <section className="wing-custom-section">
                    <div className="hud-audio-label">Weather</div>
                    <div className="wing-custom-row wing-custom-row--stack">
                        <input
                            className="wing-search wing-custom-input"
                            value={weatherDraft}
                            onChange={(e) => setWeatherDraft(e.target.value)}
                            placeholder="Weather"
                            aria-label="Weather"
                        />
                        <input
                            className="wing-search wing-custom-input"
                            value={tempDraft}
                            onChange={(e) => setTempDraft(e.target.value)}
                            placeholder="Temperature"
                            aria-label="Temperature"
                        />
                    </div>
                    <GhostButton
                        type="button"
                        className="wing-custom-apply et-btn--sm"
                        onClick={applyAtmosphere}
                        disabled={!atmosphereDirty}
                    >
                        Apply atmosphere
                    </GhostButton>
                </section>
                <section className="wing-custom-section">
                    <div className="hud-audio-label">Chapters</div>
                    <label className="wing-custom-check">
                        <input
                            type="checkbox"
                            checked={chaptersEnabled}
                            onChange={(e) => toggleChapters(e.target.checked)}
                        />
                        <span>Track chapters in this chat</span>
                    </label>
                    {chaptersEnabled ? (
                        <>
                            <input
                                className="wing-search wing-custom-input"
                                value={chapterNameDraft}
                                onChange={(e) => setChapterNameDraft(e.target.value)}
                                placeholder="Chapter title"
                                aria-label="Chapter name"
                            />
                            <GhostButton
                                type="button"
                                className="wing-custom-apply et-btn--sm"
                                onClick={applyChapterName}
                                disabled={!chapterNameDirty}
                            >
                                Apply chapter name
                            </GhostButton>
                            <input
                                type="number"
                                min={1}
                                max={500}
                                className="wing-search wing-custom-input wing-custom-input--narrow"
                                value={chapterTurnsDraft}
                                onChange={(e) => setChapterTurnsDraft(e.target.value)}
                                aria-label="Turns per chapter"
                            />
                            <GhostButton
                                type="button"
                                className="wing-custom-apply et-btn--sm"
                                onClick={applyChapterPacing}
                                disabled={!chapterDirty}
                            >
                                Apply chapter pacing
                            </GhostButton>
                        </>
                    ) : null}
                </section>
                <section className="wing-custom-section">
                    <div className="hud-audio-label">Narration length</div>
                    <CustomSelect
                        value={p.narration_verbosity || sessionPrefs?.narration_verbosity || 'normal'}
                        onChange={(v) => pushPatch({ narration_verbosity: v })}
                        options={VERBOSITY_OPTIONS}
                    />
                </section>
                </fieldset>
            </div>
        );
    }

    return (
        <div className="wing-custom-stack">
            {prefsLoadNotice}
            <fieldset disabled={!prefsLoaded} style={{ border: 'none', margin: 0, padding: 0, minWidth: 0 }}>
            <WingSection id="systems" title="Systems" defaultOpen={false}>
                {systemsSection}
            </WingSection>
            <WingSection id="atmosphere" title="Atmosphere">
            <section className="wing-custom-section">
                <div className="hud-audio-label">Scene</div>
                <input
                    className="wing-search wing-custom-input"
                    value={sceneDraft}
                    onChange={(e) => {
                        const v = e.target.value;
                        setSceneDraft(v);
                        pushPatch({ scene: v });
                    }}
                    placeholder="Location or scene title…"
                    aria-label="Scene name"
                />
            </section>

            <section className="wing-custom-section">
                <div className="hud-audio-label">Author&apos;s note</div>
                <textarea
                    className="wing-search wing-custom-input et-home-deploy-note"
                    value={authorNoteDraft}
                    onChange={(e) => {
                        const v = e.target.value;
                        setAuthorNoteDraft(v);
                        pushPatch({ author_note: v });
                    }}
                    placeholder="How this session should be played. Empty leaves it off."
                    aria-label="Author's note"
                    rows={3}
                />
            </section>

            <section className="wing-custom-section">
                <div className="hud-audio-label">World time</div>
                <CustomSelect
                    value={timeMode}
                    onChange={(v) => applyTimeMode(v)}
                    options={TIME_PRESETS}
                />
                {timeMode === 'custom' ? (
                    <>
                        <div className="wing-custom-row">
                            <input
                                type="number"
                                min={0}
                                max={1440}
                                className="wing-search wing-custom-input wing-custom-input--narrow"
                                value={customMinutes}
                                onChange={(e) => setCustomMinutes(e.target.value)}
                                onKeyDown={(e) => {
                                    if (e.key === 'Enter') {
                                        e.preventDefault();
                                        applyCustomMinutes();
                                    }
                                }}
                                aria-label="Minutes advanced per turn"
                            />
                        </div>
                        <div className="wing-custom-row">
                            <GhostButton
                                type="button"
                                className="wing-custom-apply et-btn--sm"
                                onClick={applyCustomMinutes}
                                disabled={!customMinutesDirty}
                            >
                                Apply custom pace
                            </GhostButton>
                        </div>
                    </>
                ) : null}
            </section>

            <section className="wing-custom-section">
                <div className="hud-audio-label">Off-screen beats</div>
                <p className="wing-custom-hint">
                    People who are not with you can meet. A separate cheap model
                    writes one or two sentences about what they did. You only hear
                    it if you were there, or if someone who was there is with you.
                    That model is Settings → Models → Off-screen beats, not the
                    story model. A higher temperature there is on purpose, so the
                    lines vary. The default is every 12 of your turns. More often
                    than every 10 starts to feel like too much is happening.
                    When a day or more of story time passes, people and
                    factions who are elsewhere also get on with their goals.
                    Nobody finishes one without you.
                </p>
                <label className="wing-custom-check">
                    <input
                        type="checkbox"
                        checked={p.offscreen_enabled !== false}
                        onChange={(e) => pushPatch({ offscreen_enabled: e.target.checked })}
                    />
                    <span>Enabled</span>
                </label>
                <input
                    type="number"
                    min={1}
                    max={100}
                    className="wing-search wing-custom-input wing-custom-input--narrow"
                    value={offscreenTurns}
                    onChange={(e) => {
                        const v = e.target.value;
                        setOffscreenTurns(v);
                        const n = parseInt(v, 10);
                        if (Number.isFinite(n)) pushPatch({ offscreen_every_turns: n });
                    }}
                    aria-label="Turns between off-screen beats"
                />
            </section>

            <section className="wing-custom-section">
                <div className="hud-audio-label">Relationship labels</div>
                <p className="wing-custom-hint">
                    A hostile tie, such as enemies or rivals, can be renamed
                    neutral once its strength is under this number. The default
                    is 0.35. Zero keeps those labels. One lets almost any
                    strength become neutral. A crush becoming lovers is not
                    limited by this number. The card you wrote stays as it was.
                    The session remembers the new word.
                </p>
                <input
                    type="number"
                    min={0}
                    max={1}
                    step={0.05}
                    className="wing-search wing-custom-input wing-custom-input--narrow"
                    value={neutralBelow}
                    onChange={(e) => {
                        const v = e.target.value;
                        setNeutralBelow(v);
                        const n = parseFloat(v);
                        if (Number.isFinite(n)) pushPatch({ relation_neutral_below: n });
                    }}
                    aria-label="Strength under which a hostile tie can become neutral"
                />
            </section>

            <section className="wing-custom-section">
                <div className="hud-audio-label">Weather</div>
                <div className="wing-custom-row wing-custom-row--stack">
                    <input
                        className="wing-search wing-custom-input"
                        value={weatherDraft}
                        onChange={(e) => setWeatherDraft(e.target.value)}
                        onKeyDown={(e) => {
                            if (e.key === 'Enter') {
                                e.preventDefault();
                                applyAtmosphere();
                            }
                        }}
                        placeholder="Weather (e.g. overcast)"
                        aria-label="Weather"
                    />
                    <input
                        className="wing-search wing-custom-input"
                        value={tempDraft}
                        onChange={(e) => setTempDraft(e.target.value)}
                        onKeyDown={(e) => {
                            if (e.key === 'Enter') {
                                e.preventDefault();
                                applyAtmosphere();
                            }
                        }}
                        placeholder="Temperature (e.g. chilly)"
                        aria-label="Temperature"
                    />
                </div>
                <div className="wing-custom-row">
                    <GhostButton
                        type="button"
                        className="wing-custom-apply et-btn--sm"
                        onClick={applyAtmosphere}
                        disabled={!atmosphereDirty}
                    >
                        Apply atmosphere
                    </GhostButton>
                </div>
            </section>

            <section className="wing-custom-section">
                <div className="hud-audio-label">Chapters</div>
                <label className="wing-custom-check">
                    <input
                        type="checkbox"
                        checked={chaptersEnabled}
                        onChange={(e) => toggleChapters(e.target.checked)}
                    />
                    <span>Track chapters in this chat</span>
                </label>
            </section>

            {chaptersEnabled ? (
                <>
            <section className="wing-custom-section">
                <div className="hud-audio-label">Chapter {currentChapterNum} title</div>
                <input
                    className="wing-search wing-custom-input"
                    value={chapterNameDraft}
                    onChange={(e) => setChapterNameDraft(e.target.value)}
                    onKeyDown={(e) => {
                        if (e.key === 'Enter') {
                            e.preventDefault();
                            applyChapterName();
                        }
                    }}
                    placeholder="Name this chapter"
                    aria-label={`Chapter ${currentChapterNum} name`}
                />
                <div className="wing-custom-row">
                    <GhostButton
                        type="button"
                        className="wing-custom-apply et-btn--sm"
                        onClick={applyChapterName}
                        disabled={!chapterNameDirty}
                    >
                        Apply chapter name
                    </GhostButton>
                </div>
            </section>

            <section className="wing-custom-section">
                <div className="hud-audio-label">Turns until next chapter</div>
                <div className="wing-custom-row">
                    <input
                        type="number"
                        min={1}
                        max={500}
                        className="wing-search wing-custom-input wing-custom-input--narrow"
                        value={chapterTurnsDraft}
                        onChange={(e) => setChapterTurnsDraft(e.target.value)}
                        onKeyDown={(e) => {
                            if (e.key === 'Enter') {
                                e.preventDefault();
                                applyChapterPacing();
                            }
                        }}
                        aria-label="Turns per chapter"
                    />
                </div>
                <div className="wing-custom-row">
                    <GhostButton
                        type="button"
                        className="wing-custom-apply et-btn--sm"
                        onClick={applyChapterPacing}
                        disabled={!chapterDirty}
                    >
                        Apply chapter pacing
                    </GhostButton>
                </div>
            </section>
                </>
            ) : null}
            </WingSection>

            <WingSection id="presentation" title="Presentation">
            <section className="wing-custom-section">
                <div className="hud-audio-label">Narration length</div>
                <CustomSelect
                    value={p.narration_verbosity || sessionPrefs?.narration_verbosity || 'normal'}
                    onChange={(v) => pushPatch({ narration_verbosity: v })}
                    options={VERBOSITY_OPTIONS}
                />
            </section>

            <section className="wing-custom-section">
                <div className="hud-audio-label">Style steering</div>
                <p className="wing-custom-hint">
                    After a few /good or /bad ratings, a small background model
                    writes style notes for the narrator. Turn this off to stop that.
                    The model is Settings → Models → Style notes.
                </p>
                <label className="wing-custom-check">
                    <input
                        type="checkbox"
                        checked={p.style_steering_enabled !== false}
                        onChange={(e) => pushPatch({ style_steering_enabled: e.target.checked })}
                    />
                    <span>Enabled</span>
                </label>
                <label className="wing-custom-check">
                    <input
                        type="checkbox"
                        checked={p.inherit_world_style_steering !== false}
                        onChange={(e) => pushPatch({ inherit_world_style_steering: e.target.checked })}
                    />
                    <span>Include world ratings</span>
                </label>
                {p.style_steering_pending ? (
                    <p className="wing-muted wing-custom-meta">
                        {p.style_steering_pending} pending
                    </p>
                ) : null}
            </section>

            <section className="wing-custom-section">
                <div className="hud-audio-label">Cast &amp; dialogue</div>
                <CustomSelect
                    value={p.narration_cast || sessionPrefs?.narration_cast || 'focused'}
                    onChange={(v) => pushPatch({ narration_cast: v })}
                    options={CAST_OPTIONS}
                />
            </section>

            <section className="wing-custom-section">
                <div className="hud-audio-label">Bar colors</div>
                <div className="wing-custom-row">
                    <label className="wing-color-field">
                        <span className="wing-muted">HP</span>
                        <input
                            type="color"
                            value={hpColorDraft}
                            onChange={(e) => {
                                const v = e.target.value;
                                setHpColorDraft(v);
                                pushPatch({ hp_color: v, energy_color: energyColorDraft });
                            }}
                            className="wing-color-input"
                        />
                    </label>
                    <label className="wing-color-field">
                        <span className="wing-muted">Energy</span>
                        <input
                            type="color"
                            value={energyColorDraft}
                            onChange={(e) => {
                                const v = e.target.value;
                                setEnergyColorDraft(v);
                                pushPatch({ hp_color: hpColorDraft, energy_color: v });
                            }}
                            className="wing-color-input"
                        />
                    </label>
                </div>
            </section>

            {typeof setPlayBackgroundDataUrl === 'function' ? (
                <section className="wing-custom-section">
                    <div className="hud-audio-label">Stage background</div>
                    <div className="wing-bg-panel">
                        <input
                            ref={bgFileRef}
                            type="file"
                            accept="image/*"
                            className="wing-bg-file-input"
                            style={{ display: 'none' }}
                            aria-label="Choose background image"
                            onChange={(e) => {
                                const f = e.target.files?.[0];
                                if (!f) return;
                                const reader = new FileReader();
                                reader.onload = () => {
                                    const r = reader.result;
                                    setPlayBackgroundDataUrl(typeof r === 'string' ? r : '');
                                };
                                reader.readAsDataURL(f);
                                e.target.value = '';
                            }}
                        />
                        <div className="wing-bg-actions">
                            <GhostButton
                                type="button"
                                className="hud-look-btn et-btn--sm"
                                onClick={() => bgFileRef.current?.click()}
                            >
                                Choose image…
                            </GhostButton>
                            {playBackgroundDataUrl ? (
                                <GhostButton
                                    type="button"
                                    className="hud-look-btn et-btn--sm"
                                    onClick={() => setPlayBackgroundDataUrl('')}
                                >
                                    Remove
                                </GhostButton>
                            ) : null}
                        </div>
                    </div>
                </section>
            ) : null}
            </WingSection>
            </fieldset>
            {isHostBrowser() ? <VoiceSettings notify={notify} characters={characters} /> : null}
        </div>
    );
}

function VoiceSettings({ notify, characters = [] }) {
    const [settings, setSettings] = useState(null);
    const [voices, setVoices] = useState([]);
    const [elevenKey, setElevenKey] = useState('');
    const host = isHostBrowser();

    useEffect(() => {
        let cancel = false;
        loadTtsSettings().then((data) => {
            if (!cancel && data) setSettings(data);
        }).catch(() => {});
        return () => { cancel = true; };
    }, []);

    useEffect(() => {
        if (!settings?.provider) return;
        const base = String(API_BASE || '').replace(/\/$/, '');
        fetch(`${base}/api/tts/voices?provider=${encodeURIComponent(settings.provider)}`)
            .then((r) => r.json())
            .then((data) => setVoices(Array.isArray(data.voices) ? data.voices : []))
            .catch(() => setVoices([]));
    }, [settings?.provider]);

    const save = async (patch) => {
        const base = String(API_BASE || '').replace(/\/$/, '');
        const res = await fetch(`${base}/api/tts/settings`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(patch),
        });
        const data = await res.json().catch(() => ({}));
        if (!res.ok) {
            notify(typeof data.detail === 'string' ? data.detail : 'Could not save voice', 'error');
            return;
        }
        setSettings(data);
        setElevenKey('');
    };

    if (!settings) return null;
    const voiceOptions = [
        { value: '', label: 'Default' },
        ...voices.map((name) => ({ value: name, label: name.includes('|') ? name.split('|')[0] : name })),
    ];
    const roster = [];
    const seen = new Set();
    for (const person of characters || []) {
        const name = String(person?.name || '').trim();
        const key = name.toLowerCase();
        if (!name || seen.has(key)) continue;
        seen.add(key);
        roster.push(name);
    }
    const namedVoices = settings.character_voices || {};
    return (
        <WingSection id="voice" title="Voice">
            <section className="wing-custom-section">
                <div className="hud-audio-label">Provider</div>
                <CustomSelect
                    value={settings.provider || 'system'}
                    onChange={(v) => save({ provider: v })}
                    options={[
                        { value: 'system', label: 'Windows voice' },
                        { value: 'openai', label: settings.openai_configured ? 'OpenAI' : 'OpenAI (needs a key)' },
                        { value: 'elevenlabs', label: settings.elevenlabs_configured ? 'ElevenLabs' : 'ElevenLabs (needs a key)' },
                    ]}
                />
                <div className="hud-audio-label">Read</div>
                <CustomSelect
                    value={settings.spans || 'both'}
                    onChange={(v) => save({ spans: v })}
                    options={[
                        { value: 'both', label: 'Narration and speech' },
                        { value: 'speech', label: 'Spoken lines only' },
                        { value: 'narration', label: 'Narration only' },
                    ]}
                />
                <label className="wing-custom-check">
                    <input
                        type="checkbox"
                        checked={Boolean(settings.auto_read)}
                        onChange={(e) => save({ auto_read: e.target.checked })}
                    />
                    {' '}Read new replies aloud
                </label>
                <div className="hud-audio-label">Narrator voice</div>
                <CustomSelect
                    value={settings.narrator_voice || ''}
                    onChange={(v) => save({ narrator_voice: v })}
                    options={voiceOptions}
                />
                <div className="hud-audio-label">Character voice</div>
                <CustomSelect
                    value={settings.character_voice || ''}
                    onChange={(v) => save({ character_voice: v })}
                    options={voiceOptions}
                />
                {roster.map((name) => (
                    <div key={name}>
                        <div className="hud-audio-label">{name}</div>
                        <CustomSelect
                            value={namedVoices[name] || ''}
                            onChange={(v) => {
                                const next = { ...namedVoices };
                                if (v) next[name] = v;
                                else delete next[name];
                                save({ character_voices: next });
                            }}
                            options={[
                                { value: '', label: 'Shared character voice' },
                                ...voiceOptions.filter((opt) => opt.value),
                            ]}
                        />
                    </div>
                ))}
                {host && settings.provider === 'elevenlabs' ? (
                    <label className="hud-audio-label">
                        ElevenLabs key
                        <input
                            type="password"
                            className="wing-search wing-custom-input"
                            value={elevenKey}
                            placeholder={settings.elevenlabs_configured ? 'Saved on this computer' : 'Paste a key'}
                            onChange={(e) => setElevenKey(e.target.value)}
                            onBlur={() => {
                                if (elevenKey.trim()) save({ elevenlabs_key: elevenKey.trim() });
                            }}
                            autoComplete="off"
                        />
                    </label>
                ) : null}
                {host && settings.provider === 'openai' && !settings.openai_configured ? (
                    <p className="wing-muted wing-custom-hint">Set the OpenAI key under Settings, Models. It stays on this computer.</p>
                ) : null}
            </section>
        </WingSection>
    );
}
