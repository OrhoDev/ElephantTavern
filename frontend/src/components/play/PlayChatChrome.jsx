import './chat.css';
import { useSpring, animated } from '@react-spring/web';
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import CharacterCard from '../hud/CharacterCard';
import HistoryPanel from '../hud/HistoryPanel';
import AnalystLogs from './AnalystLogs';
import GhostButton from '../ui/GhostButton';
import CustomSelect from '../ui/CustomSelect';
import InteractiveItem from '../ui/InteractiveItem';
import PrimaryButton from '../ui/PrimaryButton';
import { Icons } from '../ui/Icons';
import { SPRING_SNAPPY } from '../../springs';
import { buildMemoryFacts, factsAsTriples } from '../../utils/memoryFacts';

const API_BASE = 'http://127.0.0.1:8000';

/** Global library row shape or legacy string filenames. */
function playTrackSelectOptions(tracks) {
    return (tracks || [])
        .map((t) => {
            if (typeof t === 'string') {
                const s = t.trim();
                return s ? { label: s, value: s } : null;
            }
            const f = String(t?.file ?? '').trim();
            if (!f) return null;
            const lbl = String(t?.name ?? f).trim() || f;
            return { label: lbl, value: f };
        })
        .filter(Boolean);
}

function inventoryItemImageUrl(it) {
    if (!it || typeof it !== 'object') return null;
    const keys = ['image', 'img', 'icon', 'portrait', 'image_url', 'thumbnail', 'sprite', 'url'];
    for (const k of keys) {
        const v = it[k];
        if (typeof v === 'string' && /^https?:\/\//i.test(v.trim())) return v.trim();
    }
    return null;
}

function inventoryItemLabel(it) {
    return String(it?.name || it?.id || '?').trim() || '?';
}

/** Roster entry is the session player (canonical id/char_key or display name fuzzy match). */
function characterMatchesUserToken(c, userToken) {
    const ut = String(userToken ?? '').trim().toLowerCase();
    if (!ut) return false;
    const cid = String(c?.character_id ?? c?.char_key ?? '')
        .trim()
        .toLowerCase();
    if (cid && cid === ut) return true;
    const name = String(c?.name ?? '')
        .trim()
        .toLowerCase();
    if (!name) return false;
    if (name === ut) return true;
    if (ut.includes(name) || name.includes(ut)) return true;
    return false;
}

function RailIcon({ label, active, onClick, children }) {
    return (
        <GhostButton
            type="button"
            className={`play-rail-icon ${active ? 'active' : ''}`}
            onClick={onClick}
            title={label}
            aria-label={label}
            aria-pressed={active}
        >
            <span className="play-rail-icon-sq">{children}</span>
        </GhostButton>
    );
}

/** Lore body: preserve paragraph breaks and single newlines (world.json / bios are plain text). */
function LoreEntryBody({ text }) {
    const raw = text == null ? '' : String(text);
    if (!raw.trim()) {
        return <p className="wing-muted wing-lore-empty-body">No body text.</p>;
    }
    const blocks = raw
        .split(/\n\s*\n/)
        .map((b) => b.trim())
        .filter(Boolean);
    return (
        <div className="wing-lore-body">
            {blocks.map((block, i) => {
                const lines = block.split('\n');
                return (
                    <p key={i} className="wing-lore-para">
                        {lines.map((line, j) => (
                            <span key={j}>
                                {j > 0 ? <br /> : null}
                                {line}
                            </span>
                        ))}
                    </p>
                );
            })}
        </div>
    );
}

const CHRONO_DOW = ['SUN', 'MON', 'TUE', 'WED', 'THU', 'FRI', 'SAT'];

function ChronoLiveBlock({ chronoState, scene, placement = 'top' }) {
    const ch = chronoState || {};
    const enabled = !!ch.enabled;
    const day = Number(ch.day) || 1;
    const minutes = Math.max(0, Math.min(24 * 60 - 1, Number(ch.minutes) || 0));
    const h24 = Math.floor(minutes / 60);
    const mm = minutes % 60;
    const isPm = h24 >= 12;
    const h12 = h24 % 12 === 0 ? 12 : h24 % 12;
    const hh = String(h12).padStart(2, '0');
    const mmStr = String(mm).padStart(2, '0');
    const clock = `${hh}:${mmStr}`;
    const tick = Number(ch.minutes_per_turn) || 5;
    // Engine: each midnight wrap increments `day`. Week strip = start_weekday (0=SUN) + (day-1), mod 7.
    const startWeekday = Math.max(0, Math.min(6, Number(ch.start_weekday) || 0));
    const dowIndex = (startWeekday + Math.max(1, day) - 1) % 7;
    return (
        <div className={`wing-chrono-block ${placement === 'footer' ? 'wing-chrono-block--footer' : ''}`}>
            <div className="wing-chrono-dow" aria-hidden>
                {CHRONO_DOW.map((label, i) => (
                    <span key={label} className={`wing-chrono-dow-item ${i === dowIndex ? 'is-active' : 'is-dim'}`}>
                        {label}
                    </span>
                ))}
            </div>
            <div className="wing-chrono-digital-main">
                <div className="wing-chrono-ampm" aria-hidden>
                    <span className={!isPm ? 'is-active' : 'is-dim'}>AM</span>
                    <span className={isPm ? 'is-active' : 'is-dim'}>PM</span>
                </div>
                <div className="wing-chrono-digital-face" role="timer" aria-label={`In-world time ${clock}`}>
                    <span className="wing-chrono-digital-digits">{hh}</span>
                    <span className="wing-chrono-digital-colon" aria-hidden>
                        <span className="wing-chrono-digital-colon-dot" />
                        <span className="wing-chrono-digital-colon-dot" />
                    </span>
                    <span className="wing-chrono-digital-digits">{mmStr}</span>
                </div>
                <div className="wing-chrono-day-badge" title="In-world day count">
                    <span className="wing-chrono-day-badge-lbl">Day</span>
                    <span className="wing-chrono-day-badge-num">{day}</span>
                </div>
            </div>
            <div className="wing-chrono-grid">
                <div className="wing-chrono-cell">
                    <span className="wing-chrono-lbl">Weather</span>
                    <span className="wing-chrono-val wing-chrono-placeholder">—</span>
                </div>
                <div className="wing-chrono-cell">
                    <span className="wing-chrono-lbl">Temp</span>
                    <span className="wing-chrono-val wing-chrono-placeholder">—</span>
                </div>
            </div>
            <p className="wing-chrono-meta">
                +{tick}m per turn · {enabled ? 'tracker on' : 'tracker off'}
            </p>
            <div className="wing-chrono-location">
                <span className="wing-chrono-location-lbl">Location</span>
                <span className="wing-chrono-location-val">{scene?.trim() ? scene : '—'}</span>
            </div>
        </div>
    );
}

export default function PlayChatChrome({
    narrative,
    worldName,
    worldConfig,
    characters,
    scene,
    userChar,
    turnCount,
    patchCharacter,
    directStatEdit,
    fontMode,
    setFontMode,
    viewMode,
    setViewMode,
    isMuted,
    setIsMuted,
    tracks,
    currentTrack,
    setCurrentTrack,
    musicPlaybackActive,
    setMusicPlaybackActive,
    isDemoMode,
    turnLog,
    eventLog,
    worldState,
    turns,
    sessionId,
    onMemoryHoverEngineTurn,
    savedSessions,
    loadSession,
    deleteSession,
    chronoState,
    playMode,
    tokenEconomyPreset,
    setTokenEconomyPreset: _setTokenEconomyPreset,
    setPlayTopTab,
    /** Last engine diagnostics (prompt_blocks ≈ injected prompt sections). */
    diagnostics = null,
    leftWingOpen,
    leftWingTab,
    setLeftWingOpen,
    setLeftWingTab,
    rightWingOpen,
    rightWingTab,
    setRightWingOpen,
    setRightWingTab,
    onNewChat,
    playBackgroundDataUrl = '',
    setPlayBackgroundDataUrl,
}) {
    const bgFileRef = useRef(null);
    const trackSelectOptions = useMemo(() => playTrackSelectOptions(tracks), [tracks]);
    const selectLeft = (tab) => {
        if (leftWingOpen && leftWingTab === tab) {
            setLeftWingOpen(false);
            return;
        }
        setLeftWingTab(tab);
        setLeftWingOpen(true);
    };

    const selectRight = (tab) => {
        if (rightWingOpen && rightWingTab === tab) {
            setRightWingOpen(false);
            return;
        }
        setRightWingTab(tab);
        setRightWingOpen(true);
    };

    const leftDrawerSpring = useSpring({
        transform: leftWingOpen ? 'translateX(0px)' : 'translateX(-320px)',
        opacity: leftWingOpen ? 1 : 0,
        config: SPRING_SNAPPY,
    });

    const rightDrawerSpring = useSpring({
        transform: rightWingOpen ? 'translateX(0px)' : 'translateX(320px)',
        opacity: rightWingOpen ? 1 : 0,
        config: SPRING_SNAPPY,
    });

    const uiCfg = worldConfig?.ui_config || {};
    const resourceConfig = uiCfg.resources || [];
    const showCooldowns = uiCfg.show_cooldowns !== false;
    const fallbackResources =
        resourceConfig.length > 0
            ? resourceConfig
            : (() => {
                  const math = worldConfig?.system_math || {};
                  const res = [];
                  if (math.health_stat)
                      res.push({ key: 'hp', display: math.health_stat, color: 'var(--resource-hp)', max_key: 'max_hp' });
                  if (math.energy_stat)
                      res.push({
                          key: 'energy',
                          display: math.energy_stat,
                          color: 'var(--resource-energy)',
                          max_key: 'max_energy',
                      });
                  return res;
              })();

    const [loreEntries, setLoreEntries] = useState([]);
    const [lorePeopleQuery, setLorePeopleQuery] = useState('');
    const [loreWorldQuery, setLoreWorldQuery] = useState('');
    const [loreSelPerson, setLoreSelPerson] = useState(null);
    const [loreSelWorld, setLoreSelWorld] = useState(null);

    useEffect(() => {
        if (leftWingTab !== 'atlas' || !leftWingOpen) return;
        fetch(`${API_BASE}/api/world_lore?world=${encodeURIComponent(worldName)}`)
            .then((r) => r.json())
            .then((d) => {
                const entries = Array.isArray(d.entries) ? d.entries : [];
                setLoreEntries(entries);
                if (entries.length > 0) {
                    const firstP = entries.find(e => e.category === 'People');
                    if (firstP) setLoreSelPerson(firstP);
                    const firstW = entries.find(e => e.category !== 'People');
                    if (firstW) setLoreSelWorld(firstW);
                }
            })
            .catch(() => setLoreEntries([]));
    }, [leftWingTab, leftWingOpen, worldName]);

    const lorePeopleFiltered = useMemo(() => {
        const q = lorePeopleQuery.trim().toLowerCase();
        const base = loreEntries.filter((e) => e.category === 'People');
        if (!q) return base;
        return base.filter(
            (e) =>
                (e.title && e.title.toLowerCase().includes(q)) ||
                (e.body && e.body.toLowerCase().includes(q)),
        );
    }, [loreEntries, lorePeopleQuery]);

    const loreWorldFiltered = useMemo(() => {
        const q = loreWorldQuery.trim().toLowerCase();
        const base = loreEntries.filter((e) => e.category !== 'People');
        if (!q) return base;
        return base.filter(
            (e) =>
                (e.title && e.title.toLowerCase().includes(q)) ||
                (e.category && e.category.toLowerCase().includes(q)) ||
                (e.body && e.body.toLowerCase().includes(q)),
        );
    }, [loreEntries, loreWorldQuery]);

    useEffect(() => {
        if (!loreSelPerson) return;
        if (!lorePeopleFiltered.some((e) => e.id === loreSelPerson.id)) setLoreSelPerson(null);
    }, [lorePeopleFiltered, loreSelPerson]);

    useEffect(() => {
        if (!loreSelWorld) return;
        if (!loreWorldFiltered.some((e) => e.id === loreSelWorld.id)) setLoreSelWorld(null);
    }, [loreWorldFiltered, loreSelWorld]);

    const player = useMemo(
        () => (characters || []).find((c) => characterMatchesUserToken(c, userChar)),
        [characters, userChar],
    );

    const rosterWithoutPlayer = useMemo(
        () => (characters || []).filter((c) => !characterMatchesUserToken(c, userChar)),
        [characters, userChar],
    );
    const invList = player?.state?.inventory || player?.inventory || [];

    const memoryFacts = useMemo(
        () => buildMemoryFacts({ worldState, eventLog, characters }),
        [worldState, eventLog, characters],
    );
    const blockTriples = useMemo(() => {
        const pb = diagnostics?.prompt_blocks;
        if (!pb || typeof pb !== 'object') return [];
        return Object.entries(pb)
            .filter(([, v]) => v != null && String(v).trim())
            .map(([k, v]) => ({
                id: `diag-pb-${k}`,
                subj: String(k).replace(/_/g, ' '),
                pred: '§',
                obj: String(v).trim().split('\n')[0].slice(0, 240),
            }));
    }, [diagnostics]);

    const triples = useMemo(() => [...blockTriples, ...factsAsTriples(memoryFacts)], [blockTriples, memoryFacts]);
    const pulseRef = useRef(null);
    useEffect(() => {
        const el = pulseRef.current;
        if (!el) return;
        el.scrollTop = el.scrollHeight;
    }, [triples.length, rightWingTab, rightWingOpen]);

    const [prefs, setPrefs] = useState({
        narration_temperature: 0.35,
        decision_temperature: 0.15,
        failure_temperature: 0.25,
        top_p: 0.95,
        model: 'llama-3.3-70b-versatile',
    });
    const [groqDraft, setGroqDraft] = useState('');
    const [hasKeyOverride, setHasKeyOverride] = useState(false);

    useEffect(() => {
        if (rightWingTab !== 'settings' || !rightWingOpen) return;
        fetch(`${API_BASE}/api/session_ui_prefs`)
            .then((r) => r.json())
            .then((d) => {
                if (d.inference && typeof d.inference === 'object') {
                    setPrefs((p) => ({ ...p, ...d.inference }));
                }
                setHasKeyOverride(!!d.has_groq_override);
            })
            .catch(() => {});
    }, [rightWingTab, rightWingOpen]);

    const pushPrefs = useCallback((nextInf) => {
        fetch(`${API_BASE}/api/session_ui_prefs`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ inference: nextInf }),
        }).catch(() => {});
    }, []);

    const debounceRef = useRef(null);
    const schedulePush = useCallback((patch) => {
        setPrefs((prev) => {
            const merged = { ...prev, ...patch };
            if (debounceRef.current) window.clearTimeout(debounceRef.current);
            debounceRef.current = window.setTimeout(() => pushPrefs(merged), 400);
            return merged;
        });
    }, [pushPrefs]);

    const submitGroqKey = () => {
        fetch(`${API_BASE}/api/session_ui_prefs`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ groq_api_key: groqDraft }),
        })
            .then((r) => r.json())
            .then((d) => {
                setHasKeyOverride(!!d.has_groq_override);
                setGroqDraft('');
            })
            .catch(() => {});
    };

    const toggleView = () => {
        setViewMode(viewMode === 'panels' ? 'reader' : 'panels');
    };

    return (
        <div className="play-workspace">
            <aside className="play-rail play-rail--left glass specular-edge" aria-label="Story wing">
                <RailIcon
                    label="Social — scene roster"
                    active={leftWingOpen && leftWingTab === 'social'}
                    onClick={() => selectLeft('social')}
                >
                    <svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.6" aria-hidden>
                        <path d="M17 21v-2a4 4 0 0 0-4-4H5a4 4 0 0 0-4 4v2" />
                        <circle cx="9" cy="7" r="4" />
                        <path d="M23 21v-2a4 4 0 0 0-3-3.87M16 3.13a4 4 0 0 1 0 7.75" />
                    </svg>
                </RailIcon>
                <RailIcon
                    label="Atlas — world lore"
                    active={leftWingOpen && leftWingTab === 'atlas'}
                    onClick={() => selectLeft('atlas')}
                >
                    <svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.6" aria-hidden>
                        <path d="M4 19.5A2.5 2.5 0 0 1 6.5 17H20" />
                        <path d="M6.5 2H20v20H6.5A2.5 2.5 0 0 1 4 19.5v-15A2.5 2.5 0 0 1 6.5 2z" />
                    </svg>
                </RailIcon>
                <RailIcon
                    label="Chronicles — sessions & story search"
                    active={leftWingOpen && leftWingTab === 'chronicles'}
                    onClick={() => selectLeft('chronicles')}
                >
                    <svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.6" aria-hidden>
                        <path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z" />
                        <path d="M14 2v6h6M16 13H8M16 17H8M10 9H8" />
                    </svg>
                </RailIcon>
                <RailIcon
                    label="Ambiance — layout & audio"
                    active={leftWingOpen && leftWingTab === 'ambiance'}
                    onClick={() => selectLeft('ambiance')}
                >
                    <svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.6" aria-hidden>
                        <path d="M9 18V5l12-2v13" />
                        <circle cx="6" cy="18" r="3" />
                        <circle cx="18" cy="16" r="3" />
                    </svg>
                </RailIcon>
            </aside>

            <main className="play-narrative-stage">
                <div className="play-stage-inner">{narrative}</div>
            </main>

            <aside className="play-rail play-rail--right right-rail glass specular-edge" aria-label="Engine wing">
                <RailIcon
                    label="Player vitals & inventory"
                    active={rightWingOpen && rightWingTab === 'vitals'}
                    onClick={() => selectRight('vitals')}
                >
                    <svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.6" aria-hidden>
                        <path d="M20.84 4.61a5.5 5.5 0 0 0-7.78 0L12 5.67l-1.06-1.06a5.5 5.5 0 0 0-7.78 7.78l1.06 1.06L12 21.23l7.78-7.78 1.06-1.06a5.5 5.5 0 0 0 0-7.78z" />
                    </svg>
                </RailIcon>
                <RailIcon
                    label="Memory — injected context pulse"
                    active={rightWingOpen && rightWingTab === 'memory'}
                    onClick={() => selectRight('memory')}
                >
                    <svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.6" aria-hidden>
                        <path d="M12 5a3 3 0 1 0-5.997.125 4 4 0 0 0-2.526 5.77 4 4 0 0 0 .556 6.588A4 4 0 1 0 12 18Z" />
                        <path d="M12 5a3 3 0 1 1 5.997.125 4 4 0 0 1 2.526 5.77 4 4 0 0 1-.556 6.588A4 4 0 1 1 12 18Z" />
                        <path d="M15 13h-5" />
                        <path d="M15 17h-3" />
                    </svg>
                </RailIcon>
                <RailIcon
                    label="Inference & API settings"
                    active={rightWingOpen && rightWingTab === 'settings'}
                    onClick={() => selectRight('settings')}
                >
                    <svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.6" aria-hidden>
                        <circle cx="12" cy="12" r="3" />
                        <path d="M12 1v2M12 21v2M4.22 4.22l1.42 1.42M18.36 18.36l1.42 1.42M1 12h2M21 12h2M4.22 19.78l1.42-1.42M18.36 5.64l1.42-1.42" />
                    </svg>
                </RailIcon>
                <div className="play-rail-spacer" aria-hidden />
                <RailIcon label="New chat — return to setup" active={false} onClick={() => onNewChat?.()}>
                    <svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.6" aria-hidden>
                        <path d="M12 5v14M5 12h14" strokeLinecap="round" />
                    </svg>
                </RailIcon>
            </aside>

            <animated.aside
                className="play-drawer play-drawer--dock-left glass specular-edge"
                aria-hidden={!leftWingOpen}
                style={{
                    ...leftDrawerSpring,
                    pointerEvents: leftWingOpen ? 'auto' : 'none',
                }}
            >
                    <div className="play-drawer-inner">
                        <header className="play-drawer-head">
                            <h2 className="play-drawer-title">
                                {leftWingTab === 'social' && 'Active roster'}
                                {leftWingTab === 'atlas' && 'World encyclopedia'}
                                {leftWingTab === 'chronicles' && 'Chronicles'}
                                {leftWingTab === 'ambiance' && 'Ambiance'}
                            </h2>
                        </header>
                        <div className="play-drawer-body">
                            {leftWingTab === 'social' && (
                                <>
                                    <div className="wing-scene-strip">
                                        <span className="wing-scene-lbl">Scene</span>
                                        <span className="wing-scene-val">{scene || '—'}</span>
                                        <span className="wing-turn-pill font-mono">T{turnCount}</span>
                                        {isDemoMode && <span className="hud-demo-pill">demo</span>}
                                    </div>
                                    <div className="wing-char-stack">
                                        {rosterWithoutPlayer.length === 0 && (
                                            <p className="hud-no-chars">No other characters in view yet.</p>
                                        )}
                                        {rosterWithoutPlayer.map((c, i) => (
                                            <CharacterCard
                                                key={`${c.name}-${i}`}
                                                character={c}
                                                resourceConfig={fallbackResources}
                                                showCooldowns={showCooldowns}
                                                showStatusEffects={false}
                                                index={i}
                                                onPatch={directStatEdit ? patchCharacter : undefined}
                                                godMode={!!directStatEdit && !!patchCharacter}
                                                userCharacterName={userChar}
                                                compact
                                            />
                                        ))}
                                    </div>
                                </>
                            )}
                            {leftWingTab === 'atlas' && (
                                <div className="wing-atlas-duo">
                                    <section className="wing-atlas-pane" aria-labelledby="atlas-people-title">
                                        <h3 id="atlas-people-title" className="wing-atlas-pane-title">
                                            People
                                        </h3>
                                        <input
                                            className="wing-search"
                                            placeholder="Search people…"
                                            value={lorePeopleQuery}
                                            onChange={(e) => setLorePeopleQuery(e.target.value)}
                                            aria-label="Search people"
                                        />
                                        <div className="wing-lore-split wing-lore-split--atlas-pane">
                                            <ul className="wing-lore-list wing-lore-list--atlas">
                                                {lorePeopleFiltered.length === 0 ? (
                                                    <li className="wing-lore-empty wing-muted">No matches.</li>
                                                ) : (
                                                    lorePeopleFiltered.map((e) => (
                                                        <li key={e.id}>
                                                            <GhostButton
                                                                type="button"
                                                                className={`wing-lore-item ${loreSelPerson?.id === e.id ? 'active' : ''}`}
                                                                onClick={() => setLoreSelPerson(e)}
                                                            >
                                                                <span className="wing-lore-name">{e.title}</span>
                                                            </GhostButton>
                                                        </li>
                                                    ))
                                                )}
                                            </ul>
                                            <div className="wing-lore-detail wing-lore-detail--atlas">
                                                {loreSelPerson ? (
                                                    <>
                                                        <div className="wing-lore-detail-h">{loreSelPerson.title}</div>
                                                        <div className="wing-lore-detail-meta">{loreSelPerson.category}</div>
                                                        <LoreEntryBody text={loreSelPerson.body} />
                                                    </>
                                                ) : (
                                                    <p className="wing-muted">Select a person.</p>
                                                )}
                                            </div>
                                        </div>
                                    </section>
                                    <section className="wing-atlas-pane" aria-labelledby="atlas-world-title">
                                        <h3 id="atlas-world-title" className="wing-atlas-pane-title">
                                            World &amp; lore
                                        </h3>
                                        <input
                                            className="wing-search"
                                            placeholder="Search world, locations, lore…"
                                            value={loreWorldQuery}
                                            onChange={(e) => setLoreWorldQuery(e.target.value)}
                                            aria-label="Search world and lore"
                                        />
                                        <div className="wing-lore-split wing-lore-split--atlas-pane">
                                            <ul className="wing-lore-list wing-lore-list--atlas">
                                                {loreWorldFiltered.length === 0 ? (
                                                    <li className="wing-lore-empty wing-muted">No matches.</li>
                                                ) : (
                                                    loreWorldFiltered.map((e) => (
                                                        <li key={e.id}>
                                                            <GhostButton
                                                                type="button"
                                                                className={`wing-lore-item ${loreSelWorld?.id === e.id ? 'active' : ''}`}
                                                                onClick={() => setLoreSelWorld(e)}
                                                            >
                                                                <span className="wing-lore-cat">{e.category}</span>
                                                                <span className="wing-lore-name">{e.title}</span>
                                                            </GhostButton>
                                                        </li>
                                                    ))
                                                )}
                                            </ul>
                                            <div className="wing-lore-detail wing-lore-detail--atlas">
                                                {loreSelWorld ? (
                                                    <>
                                                        <div className="wing-lore-detail-h">{loreSelWorld.title}</div>
                                                        <div className="wing-lore-detail-meta">{loreSelWorld.category}</div>
                                                        <LoreEntryBody text={loreSelWorld.body} />
                                                    </>
                                                ) : (
                                                    <p className="wing-muted">Select a lore entry.</p>
                                                )}
                                            </div>
                                        </div>
                                    </section>
                                </div>
                            )}
                            {leftWingTab === 'chronicles' && (
                                <>
                                    <div className="wing-sessions-block">
                                        <div className="wing-subhead">Saved sessions</div>
                                        <ul className="wing-session-list">
                                            {(savedSessions || []).slice(0, 40).map((s) => (
                                                <li key={s.session_id} className="wing-session-row">
                                                    <GhostButton
                                                        type="button"
                                                        className="wing-session-load"
                                                        onClick={() => loadSession(s.session_id)}
                                                    >
                                                        {s.label || s.scene || s.session_id}
                                                    </GhostButton>
                                                    <span className="wing-session-meta">
                                                        {s.world} · {s.turn_log_count ?? s.turn_count ?? '—'} turns
                                                    </span>
                                                    <GhostButton
                                                        type="button"
                                                        className="wing-session-del"
                                                        onClick={() => deleteSession(s.session_id)}
                                                        title="Delete save"
                                                    >
                                                        ×
                                                    </GhostButton>
                                                </li>
                                            ))}
                                        </ul>
                                    </div>
                                    <HistoryPanel
                                        isOpen
                                        embedInDrawer
                                        dialogueOnly
                                        turnLog={turnLog}
                                        eventLog={eventLog}
                                        worldState={worldState}
                                        characters={characters}
                                        turns={turns}
                                        sessionId={sessionId}
                                        onMemoryHoverEngineTurn={onMemoryHoverEngineTurn}
                                    />
                                </>
                            )}
                            {leftWingTab === 'ambiance' && (
                                <>
                                    <div className="hud-look">
                                        <div className="hud-look-label">Layout & type</div>
                                        <div className="hud-look-row">
                                            <GhostButton type="button" className="hud-look-btn" onClick={toggleView} title="Layout">
                                                {viewMode === 'panels' ? 'Storybook layout' : 'Reader layout'}
                                            </GhostButton>
                                            <GhostButton
                                                type="button"
                                                className="hud-look-btn"
                                                onClick={() => setFontMode(fontMode === 'jjk' ? 'neutral' : 'jjk')}
                                                title="Typography"
                                            >
                                                {fontMode === 'jjk' ? 'Themed type' : 'Clean type'}
                                            </GhostButton>
                                        </div>
                                    </div>
                                    <div className="hud-audio">
                                        <div className="hud-audio-label">Sound</div>
                                        <div className="hud-audio-row">
                                            <GhostButton
                                                type="button"
                                                className="hud-icon-btn"
                                                onClick={() => setMusicPlaybackActive(!musicPlaybackActive)}
                                                title={musicPlaybackActive ? 'Pause background music' : 'Play background music'}
                                                aria-pressed={musicPlaybackActive}
                                            >
                                                {musicPlaybackActive ? (
                                                    <>
                                                        <Icons.Pause className="hud-audio-glyph" aria-hidden />
                                                        Pause
                                                    </>
                                                ) : (
                                                    <>
                                                        <Icons.Play className="hud-audio-glyph" aria-hidden />
                                                        Play
                                                    </>
                                                )}
                                            </GhostButton>
                                            <GhostButton type="button" className="hud-icon-btn" onClick={() => setIsMuted(!isMuted)}>
                                                {isMuted ? 'Unmute' : 'Mute'}
                                            </GhostButton>
                                        </div>
                                        {trackSelectOptions.length > 0 ? (
                                            <CustomSelect
                                                value={currentTrack}
                                                onChange={setCurrentTrack}
                                                upwards
                                                options={trackSelectOptions}
                                            />
                                        ) : (
                                            <p className="hud-muted">No tracks yet. Add audio in Studio → Library.</p>
                                        )}
                                    </div>
                                    {setPlayBackgroundDataUrl && (
                                        <div className="wing-bg-panel">
                                            <div className="hud-audio-label">Stage background</div>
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
                                                    className="hud-look-btn"
                                                    onClick={() => bgFileRef.current?.click()}
                                                >
                                                    Choose image…
                                                </GhostButton>
                                                {playBackgroundDataUrl ? (
                                                    <GhostButton
                                                        type="button"
                                                        className="hud-look-btn"
                                                        onClick={() => setPlayBackgroundDataUrl('')}
                                                    >
                                                        Remove
                                                    </GhostButton>
                                                ) : null}
                                            </div>
                                        </div>
                                    )}
                                </>
                            )}
                        </div>
                    </div>
            </animated.aside>

            <animated.aside
                className="play-drawer play-drawer--dock-right glass specular-edge"
                aria-hidden={!rightWingOpen}
                style={{
                    ...rightDrawerSpring,
                    pointerEvents: rightWingOpen ? 'auto' : 'none',
                }}
            >
                    <div className="play-drawer-inner">
                        <header className="play-drawer-head">
                            <h2 className="play-drawer-title">
                                {rightWingTab === 'vitals' && 'Player & loadout'}
                                {rightWingTab === 'memory' && 'Context pulse'}
                                {rightWingTab === 'settings' && 'Inference'}
                            </h2>
                        </header>
                        <div className="play-drawer-body">
                            {rightWingTab === 'vitals' && (
                                <>
                                    {!player && <p className="wing-muted">No player character in scene.</p>}
                                    {player && (
                                        <>
                                            <CharacterCard
                                                character={player}
                                                resourceConfig={fallbackResources}
                                                showCooldowns={showCooldowns}
                                                showStatusEffects={false}
                                                index={0}
                                                onPatch={directStatEdit ? patchCharacter : undefined}
                                                godMode={!!directStatEdit && !!patchCharacter}
                                                userCharacterName={userChar}
                                                compact
                                            />
                                            <div className="wing-subhead wing-subhead--sp">Inventory</div>
                                            <div className="wing-inv-hud" role="list" aria-label="Inventory">
                                                {(!invList || invList.length === 0) && (
                                                    <span className="wing-inv-hud-empty wing-muted">Empty</span>
                                                )}
                                                {Array.isArray(invList) &&
                                                    invList.map((it) => {
                                                        const label = inventoryItemLabel(it);
                                                        const img = inventoryItemImageUrl(it);
                                                        const q = Number(it.qty || 1);
                                                        const short =
                                                            label.length > 12 ? `${label.slice(0, 10)}…` : label;
                                                        return (
                                                            <div
                                                                key={it.id || `${label}-${q}`}
                                                                className="wing-inv-slot font-mono"
                                                                role="listitem"
                                                                title={q > 1 ? `${label} ×${q}` : label}
                                                            >
                                                                {img ? (
                                                                    <img
                                                                        src={img}
                                                                        alt=""
                                                                        className="wing-inv-slot-img"
                                                                        onError={(e) => {
                                                                            e.target.style.display = 'none';
                                                                        }}
                                                                    />
                                                                ) : (
                                                                    <span className="wing-inv-slot-text">{short}</span>
                                                                )}
                                                                {q > 1 ? (
                                                                    <span className="wing-inv-slot-qty">×{q}</span>
                                                                ) : null}
                                                            </div>
                                                        );
                                                    })}
                                            </div>
                                        </>
                                    )}
                                    <ChronoLiveBlock chronoState={chronoState} scene={scene} placement="footer" />
                                </>
                            )}
                            {rightWingTab === 'memory' && (
                                <AnalystLogs diagnostics={diagnostics} />
                            )}
                            {rightWingTab === 'settings' && (
                                <>
                                    <label className="wing-set-label">Groq API key</label>
                                    <div className="wing-key-row">
                                        <input
                                            type="password"
                                            className="wing-search"
                                            placeholder={hasKeyOverride ? '•••• override active' : 'Paste key…'}
                                            value={groqDraft}
                                            onChange={(e) => setGroqDraft(e.target.value)}
                                        />
                                        <PrimaryButton type="button" className="wing-btn" onClick={submitGroqKey}>
                                            Apply
                                        </PrimaryButton>
                                    </div>
                                    <GhostButton
                                        type="button"
                                        className="wing-linkish"
                                        onClick={() =>
                                            fetch(`${API_BASE}/api/session_ui_prefs`, {
                                                method: 'POST',
                                                headers: { 'Content-Type': 'application/json' },
                                                body: JSON.stringify({ groq_api_key: '' }),
                                            }).then(() => {
                                                setHasKeyOverride(false);
                                            })
                                        }
                                    >
                                        Clear override (use .env)
                                    </GhostButton>

                                    <label className="wing-set-label">Model</label>
                                    <input
                                        className="wing-search font-mono"
                                        value={prefs.model || ''}
                                        onChange={(e) => schedulePush({ model: e.target.value })}
                                    />

                                    <label className="wing-set-label">
                                        Narration temperature <span className="wing-val">{prefs.narration_temperature}</span>
                                    </label>
                                    <input
                                        type="range"
                                        min={0}
                                        max={1.2}
                                        step={0.05}
                                        value={prefs.narration_temperature ?? 0.35}
                                        onChange={(e) => schedulePush({ narration_temperature: parseFloat(e.target.value) })}
                                    />
                                    <label className="wing-set-label">
                                        Decision temperature <span className="wing-val">{prefs.decision_temperature}</span>
                                    </label>
                                    <input
                                        type="range"
                                        min={0}
                                        max={0.8}
                                        step={0.05}
                                        value={prefs.decision_temperature ?? 0.15}
                                        onChange={(e) => schedulePush({ decision_temperature: parseFloat(e.target.value) })}
                                    />
                                    <label className="wing-set-label">
                                        Failure-path temperature <span className="wing-val">{prefs.failure_temperature}</span>
                                    </label>
                                    <input
                                        type="range"
                                        min={0}
                                        max={0.8}
                                        step={0.05}
                                        value={prefs.failure_temperature ?? 0.25}
                                        onChange={(e) => schedulePush({ failure_temperature: parseFloat(e.target.value) })}
                                    />
                                    <label className="wing-set-label">
                                        Top-P <span className="wing-val">{prefs.top_p}</span>
                                    </label>
                                    <input
                                        type="range"
                                        min={0.05}
                                        max={1}
                                        step={0.05}
                                        value={prefs.top_p ?? 0.95}
                                        onChange={(e) => schedulePush({ top_p: parseFloat(e.target.value) })}
                                    />

                                    <div className="wing-subhead wing-subhead--sp">Also in Advanced</div>
                                    <p className="wing-muted">
                                        Mode: <strong className="font-mono">{playMode}</strong> · Token economy:{' '}
                                        <strong className="font-mono">{tokenEconomyPreset}</strong>
                                    </p>
                                </>
                            )}
                        </div>
                    </div>
            </animated.aside>
        </div>
    );
}
