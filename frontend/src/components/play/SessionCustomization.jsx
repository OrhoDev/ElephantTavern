import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react';
import CustomSelect from '../ui/CustomSelect';
import GhostButton from '../ui/GhostButton';
import WingSection from './WingSection';
import { useNotifications } from '../../context/NotificationContext';

import { API_BASE } from '../../utils/apiBase';
import { chapterNumberFromTurn, getChapterName } from '../../utils/chapterNames';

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
}) {
    const { notify } = useNotifications();
    const [prefs, setPrefs] = useState(null);
    const [timeMode, setTimeMode] = useState('pause');
    const [customMinutes, setCustomMinutes] = useState('0');
    const [sceneDraft, setSceneDraft] = useState(scene || '');
    const [chapterTurnsDraft, setChapterTurnsDraft] = useState(20);
    const [chapterNameDraft, setChapterNameDraft] = useState('');
    const [weatherDraft, setWeatherDraft] = useState('');
    const [tempDraft, setTempDraft] = useState('');
    const [hpColorDraft, setHpColorDraft] = useState('#e05252');
    const [energyColorDraft, setEnergyColorDraft] = useState('#5b8af5');
    const debounceRef = useRef(null);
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

    const loadPrefs = useCallback(() => {
        fetch(`${API_BASE}/api/session/play_prefs`)
            .then((r) => r.json())
            .then((d) => {
                if (d.prefs) {
                    setPrefs(d.prefs);
                    setSceneDraft(d.prefs.scene || scene || '');
                    const mode = timeModeFromPrefs(d.prefs);
                    setTimeMode(mode);
                    if (mode === 'custom') setCustomMinutes(String(d.prefs.minutes_per_turn ?? 0));
                    onSceneChangeRef.current?.(d.prefs.scene || '');
                    onSceneDisplayChangeRef.current?.(
                        d.prefs.scene_display || d.prefs.scene || '',
                    );
                    onChronoChangeRef.current?.(d.chrono || chronoState);
                    onSessionPrefsChangeRef.current?.(d.session_prefs || d.prefs);
                }
            })
            .catch(() => {});
    }, [scene, chronoState]);

    useEffect(() => {
        if (hasFetchedRef.current) return;
        hasFetchedRef.current = true;
        loadPrefs();
    }, [loadPrefs]);

    useEffect(() => {
        setSceneDraft(scene || '');
    }, [scene]);

    const commitPatch = useCallback((patch) => {
        fetch(`${API_BASE}/api/session/play_prefs`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(patch),
        })
            .then((r) => r.json())
            .then((d) => {
                if (d.prefs) setPrefs(d.prefs);
                if (d.scene != null) onSceneChangeRef.current?.(d.scene);
                if (d.scene_display != null || d.prefs?.scene_display != null) {
                    onSceneDisplayChangeRef.current?.(
                        d.scene_display || d.prefs?.scene_display || d.scene || '',
                    );
                }
                if (d.chrono) onChronoChangeRef.current?.(d.chrono);
                if (d.session_prefs) onSessionPrefsChangeRef.current?.(d.session_prefs);
            })
            .catch(() => {});
    }, []);

    const pushPatch = useCallback(
        (patch, { immediate = false } = {}) => {
            if (debounceRef.current) window.clearTimeout(debounceRef.current);
            if (immediate) {
                commitPatch(patch);
                return;
            }
            debounceRef.current = window.setTimeout(() => commitPatch(patch), 350);
        },
        [commitPatch],
    );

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
    }, [p.weather, p.temp, sessionPrefs?.weather, sessionPrefs?.temp]);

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

    const applyAtmosphere = () => {
        pushPatch({ weather: weatherDraft, temp: tempDraft }, { immediate: true });
        notify('Atmosphere saved', 'success');
    };

    const applyChapterPacing = () => {
        const n = Math.max(1, Math.min(500, parseInt(String(chapterTurnsDraft), 10) || 20));
        setChapterTurnsDraft(n);
        pushPatch({ chapter_turns: n, chapters_enabled: true }, { immediate: true });
        notify('Chapter pacing saved', 'success');
    };

    const applyChapterName = () => {
        pushPatch(
            {
                chapter_number: currentChapterNum,
                chapter_name: chapterNameDraft,
                chapters_enabled: true,
            },
            { immediate: true },
        );
        notify('Chapter name saved', 'success');
    };

    const toggleChapters = (enabled) => {
        pushPatch({ chapters_enabled: Boolean(enabled) }, { immediate: true });
    };

    const applyCustomMinutes = () => {
        const n = Math.max(0, parseInt(customMinutes, 10) || 0);
        pushPatch({ chrono_enabled: true, minutes_per_turn: n }, { immediate: true });
        notify('World time pace saved', 'success');
    };

    return (
        <div className="wing-custom-stack">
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
                                onSessionPrefsChangeRef.current?.({
                                    ...(sessionPrefs || {}),
                                    hp_color: v,
                                    energy_color: energyColorDraft,
                                });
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
                                onSessionPrefsChangeRef.current?.({
                                    ...(sessionPrefs || {}),
                                    hp_color: hpColorDraft,
                                    energy_color: v,
                                });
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

        </div>
    );
}
