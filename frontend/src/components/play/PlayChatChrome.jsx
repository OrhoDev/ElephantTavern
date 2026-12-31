import './chat.css';
import {
    Books,
    Lock,
    LockOpen,
    CaretDoubleRight,
    CaretLeft,
    ClockClockwise,
    Crown,
    Gavel,
    Info,
    Lightbulb,
    List,
    Palette,
    UsersThree,
    Wrench,
} from '@phosphor-icons/react';
import { useSpring, animated, to } from '@react-spring/web';
import { useCallback, useEffect, useMemo, useRef, useState, memo } from 'react';
import CharacterCard from '../hud/CharacterCard';
import HistoryPanel from '../hud/HistoryPanel';
import AnalystLogs from './AnalystLogs';
import GodModePanel from './GodModePanel';
import TimelineModal from './TimelineModal';
import PlaySessionRulesScroll from './PlaySessionRulesScroll';
import SessionCustomization from './SessionCustomization';
import StoryPeople from './StoryPeople';
import StorylineList from './StorylineList';
import WingSection, { WingAccordion } from './WingSection';
import CharacterDetailPanel from './CharacterDetailPanel';
import CharacterDetailModal from './CharacterDetailModal';
import GhostButton from '../ui/GhostButton';
import PrimaryButton from '../ui/PrimaryButton';
import ModalCloseButton from '../ui/ModalCloseButton';
import CustomSelect from '../ui/CustomSelect';
import InteractiveItem from '../ui/InteractiveItem';
import { Icons } from '../ui/Icons';
import { SPRING_SHEET, SPRING_SNAPPY } from '../../springs';
import { combatActiveFromDiagnostics, diagnosticsForCombatChrome, shouldShowCombatVitals } from '../../utils/combatVitals';
import { describeApiError, errorFromResponseBody } from '../../utils/apiError';
import { resolveSpeakerKey } from '../../utils/dialogueDisplay';
import { characterMatchesUserToken, isPlayerCharacter } from '../../utils/userDisplayName';
import { isCharacterDmSession } from '../../utils/streamNarration';
import { loadStreamNarrationPref, saveStreamNarrationPref } from '../../utils/playStreaming';
import { PROSE_SIZES } from '../../utils/playPreferences';
import { persistDirectStatPref } from './AdvancedPanel';
import {
    CHRONO_BANDS,
    CHRONO_DOW_FULL,
    chronoBandFromMinutes,
    chronoWeekdayIndex,
    minutesForChronoBand,
    startWeekdayAnchor,
} from '../../utils/chronoBand';
import { chapterNumberFromTurn, getChapterName } from '../../utils/chapterNames';
import { useNarrowLayout } from '../../hooks/useNarrowLayout';
import { useBottomSheetSwipe } from '../../hooks/useBottomSheetSwipe';
import { useNotifications } from '../../context/NotificationContext';
import PlayMobileAroundIndex from './PlayMobileAroundIndex';
import { playAroundTitle } from './playAroundSections';
import { isHostBrowser } from '../../utils/pairToken';
import { usePlaySession } from '../../context/PlayProvider';

import { API_BASE } from '../../utils/apiBase';
import AnalystPendingMark from './AnalystPendingMark';
import { locationAnalystPending, timeAnalystPending } from '../../utils/analystPending';

const RAIL_ICON = 25;
const DRAWER_WIDTH = 320;
const RAIL_WIDTH = 50;
const MIN_CHAT_WIDTH = 420;

const NARRATION_PROSE_OPTIONS = [
    { label: 'Minimal', value: 'minimal' },
    { label: 'Brief', value: 'brief' },
    { label: 'Normal', value: 'normal' },
    { label: 'Rich', value: 'rich' },
    { label: 'Vivid', value: 'vivid' },
];

const NARRATION_CAST_OPTIONS = [
    { label: 'Minimal voices', value: 'minimal' },
    { label: 'Focused (1–2)', value: 'focused' },
    { label: 'Social (2–3)', value: 'social' },
    { label: 'Ensemble', value: 'ensemble' },
];

const PROSE_STEP = ['minimal', 'brief', 'normal', 'rich', 'vivid'];
const CAST_STEP = ['minimal', 'focused', 'social', 'ensemble'];

function stepPref(current, steps, delta) {
    const cur = String(current || steps[2] || steps[0]).toLowerCase();
    const idx = steps.indexOf(cur);
    const base = idx >= 0 ? idx : 2;
    const next = Math.max(0, Math.min(steps.length - 1, base + delta));
    return steps[next];
}

function workspaceNeedsWingCollapse(leftOpen, rightOpen) {
    if (!leftOpen || !rightOpen) return false;
    const needed = RAIL_WIDTH * 2
        + (leftOpen ? DRAWER_WIDTH : 0)
        + (rightOpen ? DRAWER_WIDTH : 0)
        + MIN_CHAT_WIDTH;
    return window.innerWidth < needed;
}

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

function RailIcon({ label, shortLabel, active, highlight = false, onClick, children }) {
    const tip = shortLabel || label;
    return (
        <GhostButton
            type="button"
            className={`play-rail-icon${active ? ' active' : ''}${highlight ? ' is-highlighted' : ''}`}
            onClick={onClick}
            aria-label={label}
            aria-pressed={active}
        >
            <span className="play-rail-icon-sq">{children}</span>
            <span className="play-rail-icon__tip" aria-hidden>{tip}</span>
        </GhostButton>
    );
}

function loreTitleMatch(entries, title) {
    const want = String(title || '').trim().toLowerCase();
    if (!want) return null;
    return (entries || []).find((entry) => String(entry?.title || '').trim().toLowerCase() === want) || null;
}

function loreLineParts(line, entries, onJump) {
    const raw = String(line || '');
    const parts = [];
    const re = /\[\[([^[\]]+)\]\]/g;
    let last = 0;
    let match = re.exec(raw);
    let key = 0;
    while (match) {
        if (match.index > last) parts.push(raw.slice(last, match.index));
        const title = String(match[1] || '').trim();
        const hit = loreTitleMatch(entries, title);
        if (hit && onJump) {
            parts.push(
                <button
                    key={`wiki-${key}`}
                    type="button"
                    className="wing-lore-wikilink"
                    onClick={() => onJump(hit)}
                >
                    {title || match[1]}
                </button>,
            );
        } else {
            parts.push(match[0]);
        }
        key += 1;
        last = match.index + match[0].length;
        match = re.exec(raw);
    }
    if (last < raw.length) parts.push(raw.slice(last));
    return parts;
}

function LoreEntryBody({ text, entries = [], onJump = null }) {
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
                                {loreLineParts(line, entries, onJump)}
                            </span>
                        ))}
                    </p>
                );
            })}
        </div>
    );
}

function ChronoLiveBlock({
    chronoState,
    scene,
    sceneDisplay = '',
    sessionPrefs,
    placement = 'top',
    turnCount = null,
    chaptersEnabled = false,
    chapterTurns = 20,
    chapterNames = null,
    locationPending = false,
    timePending = false,
    pinsDisabled = false,
    editsOn = false,
    onSessionPrefsChange,
    onChronoChange,
    onSceneChange,
    onSceneDisplayChange,
}) {
    const ch = chronoState || {};
    const timeOn = Boolean(chronoState) && ch.enabled !== false;
    const day = Number(ch.day) || 1;
    const minutes = Number(ch.minutes) || 0;
    const band = chronoBandFromMinutes(minutes);
    const weekdayIdx = chronoWeekdayIndex(day, ch.start_weekday);
    const weekday = CHRONO_DOW_FULL[weekdayIdx];
    const weather = sessionPrefs?.weather?.trim() || '';
    const temp = sessionPrefs?.temp?.trim() || '';
    const showTurn = turnCount != null && Number.isFinite(Number(turnCount));
    const lockTime = Boolean(sessionPrefs?.lock_time);
    const lockLocation = Boolean(sessionPrefs?.lock_location);
    const { notify } = useNotifications();
    const [pinBusy, setPinBusy] = useState(false);
    const [editingField, setEditingField] = useState(null);
    const [draft, setDraft] = useState('');
    const canInlineEdit = Boolean(editsOn && typeof onSessionPrefsChange === 'function');
    const editBusy = pinBusy || pinsDisabled;

    const applyPrefsResponse = useCallback(
        (d) => {
            if (d.chrono && typeof onChronoChange === 'function') {
                onChronoChange(d.chrono);
            }
            if (d.session_prefs) {
                onSessionPrefsChange?.(d.session_prefs);
            } else if (d.prefs) {
                onSessionPrefsChange?.({ ...(sessionPrefs || {}), ...d.prefs });
            }
            if (typeof d.scene === 'string' && typeof onSceneChange === 'function') {
                onSceneChange(d.scene);
            }
            if (typeof d.scene_display === 'string' && typeof onSceneDisplayChange === 'function') {
                onSceneDisplayChange(d.scene_display);
            } else if (typeof d.scene === 'string' && typeof onSceneDisplayChange === 'function') {
                onSceneDisplayChange(d.scene);
            }
        },
        [onChronoChange, onSceneChange, onSceneDisplayChange, onSessionPrefsChange, sessionPrefs],
    );

    const postPlayPrefs = useCallback(
        (patch) => {
            if (pinBusy || pinsDisabled || typeof onSessionPrefsChange !== 'function') return;
            setPinBusy(true);
            const revertEdit = () => {
                setEditingField(null);
                setDraft('');
            };
            fetch(`${API_BASE}/api/session/play_prefs`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify(patch),
            })
                .then(async (r) => {
                    const d = await r.json().catch(() => ({}));
                    if (!r.ok || (d.status && d.status !== 'ok')) {
                        revertEdit();
                        notify(errorFromResponseBody(d, r.status) || 'Could not save', 'error');
                        return;
                    }
                    applyPrefsResponse(d);
                    setEditingField(null);
                })
                .catch((err) => {
                    revertEdit();
                    notify(describeApiError(err, 'Could not save'), 'error');
                })
                .finally(() => setPinBusy(false));
        },
        [applyPrefsResponse, notify, onSessionPrefsChange, pinBusy, pinsDisabled],
    );

    const togglePin = useCallback(
        (patch) => {
            postPlayPrefs(patch);
        },
        [postPlayPrefs],
    );

    const advancePhase = useCallback(() => {
        postPlayPrefs({ advance_chrono_phase: true });
    }, [postPlayPrefs]);

    const beginEdit = useCallback((field, initial) => {
        if (!canInlineEdit || editBusy) return;
        setEditingField(field);
        setDraft(initial);
    }, [canInlineEdit, editBusy]);

    const cancelEdit = useCallback(() => {
        setEditingField(null);
        setDraft('');
    }, []);

    const commitLocation = useCallback(() => {
        const next = String(draft || '').trim();
        if (!next || next === String(sceneDisplay || scene || '').trim()) {
            cancelEdit();
            return;
        }
        postPlayPrefs({ scene: next });
    }, [cancelEdit, draft, postPlayPrefs, scene, sceneDisplay]);

    const commitWeather = useCallback(() => {
        const next = String(draft || '').trim();
        if (next === weather) {
            cancelEdit();
            return;
        }
        postPlayPrefs({ weather: next });
    }, [cancelEdit, draft, postPlayPrefs, weather]);

    const commitDay = useCallback(() => {
        const next = Math.max(1, parseInt(String(draft), 10) || 1);
        if (next === day) {
            cancelEdit();
            return;
        }
        postPlayPrefs({ day: next });
    }, [cancelEdit, day, draft, postPlayPrefs]);

    const setWeekday = useCallback((idx) => {
        if (!canInlineEdit || editBusy || idx === weekdayIdx) return;
        postPlayPrefs({ start_weekday: startWeekdayAnchor(idx, day) });
    }, [canInlineEdit, day, editBusy, postPlayPrefs, weekdayIdx]);

    const setBand = useCallback((label) => {
        if (!canInlineEdit || editBusy) return;
        const mins = minutesForChronoBand(label);
        if (mins == null || mins === minutes) {
            setEditingField(null);
            return;
        }
        postPlayPrefs({ minutes: mins });
    }, [canInlineEdit, editBusy, minutes, postPlayPrefs]);

    const renderPin = (locked, patchKey, lockedVal) => {
        if (typeof onSessionPrefsChange !== 'function') return null;
        const isTime = patchKey === 'lock_time';
        const busy = pinBusy || pinsDisabled;
        const title = busy
            ? (pinsDisabled ? 'Wait for turn or state update' : (isTime ? 'Lock time' : 'Lock location'))
            : locked
                ? (isTime ? 'Unlock time' : 'Unlock location')
                : (isTime ? 'Lock time' : 'Lock location');
        return (
            <button
                type="button"
                className={`wing-chrono-pin${locked ? ' is-locked' : ''}`}
                aria-pressed={locked}
                disabled={busy}
                title={title}
                onClick={() => togglePin({ [patchKey]: !lockedVal })}
            >
                {locked ? (
                    <Lock size={17} weight="fill" aria-hidden />
                ) : (
                    <LockOpen size={17} weight="bold" aria-hidden />
                )}
            </button>
        );
    };

    const locationPinBtn = renderPin(lockLocation, 'lock_location', lockLocation);
    const timePinBtn = renderPin(lockTime, 'lock_time', lockTime);
    const phaseAdvanceBtn =
        typeof onSessionPrefsChange === 'function' ? (
            <button
                type="button"
                className="wing-chrono-phase-advance"
                disabled={pinBusy || pinsDisabled}
                title={
                    pinsDisabled
                        ? 'Wait for turn or state update'
                        : 'Advance time of day to the next phase'
                }
                aria-label="Advance time of day"
                onClick={advancePhase}
            >
                <CaretDoubleRight size={17} weight="bold" aria-hidden />
            </button>
        ) : null;

    const chapterSpan = Math.max(1, Number(chapterTurns) || 20);
    const chapterNum = chapterNumberFromTurn(turnCount ?? 0, chapterSpan);
    const turnInChapter = ((Number(turnCount) || 0) % chapterSpan) + 1;
    const chapterPct = Math.min(100, (turnInChapter / chapterSpan) * 100);
    const chapterName = getChapterName(chapterNames, chapterNum);
    const locationText = (sceneDisplay || scene)?.trim() ? (sceneDisplay || scene) : '—';

    const editableValClass = (field) => (
        `wing-chrono-val${canInlineEdit ? ' wing-chrono-val--editable' : ''}${editingField === field ? ' is-editing' : ''}`
    );

    return (
        <div className={`wing-chrono-block ${placement === 'footer' ? 'wing-chrono-block--footer' : ''}${canInlineEdit ? ' wing-chrono-block--editable' : ''}`}>
            <div className="wing-chrono-facts">
                <div className="wing-chrono-cell">
                    <span className="wing-chrono-lbl">
                        Location
                        {locationPinBtn}
                    </span>
                    {editingField === 'location' ? (
                        <input
                            className="wing-chrono-edit-input"
                            value={draft}
                            onChange={(e) => setDraft(e.target.value)}
                            onBlur={commitLocation}
                            onKeyDown={(e) => {
                                if (e.key === 'Enter') commitLocation();
                                if (e.key === 'Escape') cancelEdit();
                            }}
                            autoFocus
                            disabled={editBusy}
                            aria-label="Edit location"
                        />
                    ) : (
                        <span
                            className={editableValClass('location')}
                            role={canInlineEdit ? 'button' : undefined}
                            tabIndex={canInlineEdit && !editBusy ? 0 : undefined}
                            title={canInlineEdit ? 'Click to edit location' : undefined}
                            onClick={canInlineEdit ? () => beginEdit('location', String(sceneDisplay || scene || '').trim()) : undefined}
                            onKeyDown={canInlineEdit ? (e) => {
                                if (e.key === 'Enter' || e.key === ' ') {
                                    e.preventDefault();
                                    beginEdit('location', String(sceneDisplay || scene || '').trim());
                                }
                            } : undefined}
                        >
                            <AnalystPendingMark pending={locationPending} hideValueWhenPending>
                                {locationText}
                            </AnalystPendingMark>
                        </span>
                    )}
                </div>
                {timeOn ? (
                    <div className="wing-chrono-cell">
                        <span className="wing-chrono-lbl">
                            Time
                            {phaseAdvanceBtn}
                            {timePinBtn}
                        </span>
                        <div
                            className={`wing-chrono-dow${canInlineEdit ? ' wing-chrono-dow--editable' : ''}`}
                            role={canInlineEdit ? 'group' : 'list'}
                            aria-label={`Weekday ${weekday}`}
                        >
                            {CHRONO_DOW_FULL.map((name, i) => (
                                canInlineEdit ? (
                                    <button
                                        key={name}
                                        type="button"
                                        className={`wing-chrono-dow-item ${i === weekdayIdx ? 'is-active' : 'is-dim'}`}
                                        disabled={editBusy}
                                        title={`Set weekday to ${name}`}
                                        aria-pressed={i === weekdayIdx}
                                        onClick={() => setWeekday(i)}
                                    >
                                        {name.slice(0, 3)}
                                    </button>
                                ) : (
                                    <span
                                        key={name}
                                        role="listitem"
                                        className={`wing-chrono-dow-item ${i === weekdayIdx ? 'is-active' : 'is-dim'}`}
                                    >
                                        {name.slice(0, 3)}
                                    </span>
                                )
                            ))}
                        </div>
                        {editingField === 'day' ? (
                            <input
                                className="wing-chrono-edit-input wing-chrono-edit-input--day"
                                type="number"
                                min={1}
                                value={draft}
                                onChange={(e) => setDraft(e.target.value)}
                                onBlur={commitDay}
                                onKeyDown={(e) => {
                                    if (e.key === 'Enter') commitDay();
                                    if (e.key === 'Escape') cancelEdit();
                                }}
                                autoFocus
                                disabled={editBusy}
                                aria-label="Edit story day"
                            />
                        ) : canInlineEdit ? (
                            <button
                                type="button"
                                className="wing-chrono-day-edit"
                                disabled={editBusy}
                                title="Click to edit story day"
                                onClick={() => beginEdit('day', String(day))}
                            >
                                Day {day}
                            </button>
                        ) : null}
                        {editingField === 'band' ? (
                            <div className="wing-chrono-band-picker" role="listbox" aria-label="Time of day">
                                {CHRONO_BANDS.map((row) => (
                                    <button
                                        key={row.label}
                                        type="button"
                                        role="option"
                                        aria-selected={row.label === band}
                                        className={`wing-chrono-band-chip${row.label === band ? ' is-active' : ''}`}
                                        disabled={editBusy}
                                        onClick={() => setBand(row.label)}
                                    >
                                        {row.label}
                                    </button>
                                ))}
                            </div>
                        ) : (
                            <span
                                className={editableValClass('band')}
                                role={canInlineEdit ? 'button' : 'status'}
                                tabIndex={canInlineEdit && !editBusy ? 0 : undefined}
                                aria-busy={timePending || undefined}
                                aria-label={
                                    timePending
                                        ? 'Updating in-world time'
                                        : `In-world time ${weekday}, ${band}`
                                }
                                title={canInlineEdit ? 'Click to change time of day' : undefined}
                                onClick={canInlineEdit ? () => setEditingField('band') : undefined}
                                onKeyDown={canInlineEdit ? (e) => {
                                    if (e.key === 'Enter' || e.key === ' ') {
                                        e.preventDefault();
                                        setEditingField('band');
                                    }
                                } : undefined}
                            >
                                <AnalystPendingMark pending={timePending} hideValueWhenPending>
                                    {band}
                                </AnalystPendingMark>
                            </span>
                        )}
                    </div>
                ) : null}
                <div className="wing-chrono-cell">
                    <span className="wing-chrono-lbl">Weather</span>
                    {editingField === 'weather' ? (
                        <input
                            className="wing-chrono-edit-input"
                            value={draft}
                            onChange={(e) => setDraft(e.target.value)}
                            onBlur={commitWeather}
                            onKeyDown={(e) => {
                                if (e.key === 'Enter') commitWeather();
                                if (e.key === 'Escape') cancelEdit();
                            }}
                            autoFocus
                            disabled={editBusy}
                            placeholder="e.g. overcast"
                            aria-label="Edit weather"
                        />
                    ) : (
                        <span
                            className={`${editableValClass('weather')}${!weather ? ' wing-chrono-placeholder' : ''}`}
                            role={canInlineEdit ? 'button' : undefined}
                            tabIndex={canInlineEdit && !editBusy ? 0 : undefined}
                            title={canInlineEdit ? 'Click to edit weather' : undefined}
                            onClick={canInlineEdit ? () => beginEdit('weather', weather) : undefined}
                            onKeyDown={canInlineEdit ? (e) => {
                                if (e.key === 'Enter' || e.key === ' ') {
                                    e.preventDefault();
                                    beginEdit('weather', weather);
                                }
                            } : undefined}
                        >
                            {weather || (canInlineEdit ? 'Set weather…' : '—')}
                        </span>
                    )}
                </div>
                {temp ? (
                    <div className="wing-chrono-cell">
                        <span className="wing-chrono-lbl">Temp</span>
                        <span className="wing-chrono-val">{temp}</span>
                    </div>
                ) : null}
                {showTurn ? (
                    <div className="wing-chrono-cell">
                        <span className="wing-chrono-lbl">Turn</span>
                        <span className="wing-chrono-val">{Number(turnCount)}</span>
                    </div>
                ) : null}
                {chaptersEnabled ? (
                    <div className="wing-chrono-cell">
                        <span className="wing-chrono-lbl">Chapter</span>
                        <span className="wing-chrono-val">
                            {chapterName ? `${chapterNum}: ${chapterName}` : chapterNum}
                        </span>
                        <div className="wing-chrono-chapter-meta">
                            <span className="wing-chrono-chapter-count">{turnInChapter} / {chapterSpan}</span>
                            <div
                                className="tt-progress-track"
                                aria-label={`Progress toward next chapter ${turnInChapter} of ${chapterSpan}`}
                            >
                                <div className="tt-progress-fill" style={{ width: `${chapterPct}%` }} />
                            </div>
                        </div>
                    </div>
                ) : null}
                {sessionPrefs?.narration_verbosity && sessionPrefs.narration_verbosity !== 'normal' ? (
                    <div className="wing-chrono-cell">
                        <span className="wing-chrono-lbl">Prose</span>
                        <span className="wing-chrono-val">{sessionPrefs.narration_verbosity}</span>
                    </div>
                ) : null}
                {sessionPrefs?.narration_cast && sessionPrefs.narration_cast !== 'focused' ? (
                    <div className="wing-chrono-cell">
                        <span className="wing-chrono-lbl">Cast</span>
                        <span className="wing-chrono-val">{sessionPrefs.narration_cast}</span>
                    </div>
                ) : null}
            </div>
        </div>
    );
}


function onScreenTurnIndex(root) {
    if (!root || typeof root.getBoundingClientRect !== 'function') return null;
    const rootRect = root.getBoundingClientRect();
    if (rootRect.height <= 0) return null;
    const nodes = root.querySelectorAll('[id^="et-turn-"]');
    let best = null;
    let bestArea = 0;
    nodes.forEach((node) => {
        const rect = node.getBoundingClientRect();
        const top = Math.max(rect.top, rootRect.top);
        const bottom = Math.min(rect.bottom, rootRect.bottom);
        const area = Math.max(0, bottom - top);
        const idx = Number(String(node.id).slice('et-turn-'.length));
        if (!Number.isInteger(idx) || area <= 0) return;
        if (area > bestArea || (area === bestArea && idx > best)) {
            bestArea = area;
            best = idx;
        }
    });
    return best;
}

/** Which story beat fills the chat scroller. Null until a row is actually visible. */
function useOnScreenTurnIndex(turns) {
    const [idx, setIdx] = useState(null);
    useEffect(() => {
        const root = typeof document !== 'undefined' ? document.getElementById('chat') : null;
        if (!root) return undefined;
        let frame = 0;
        const update = () => {
            frame = 0;
            const next = onScreenTurnIndex(root);
            setIdx((prev) => (prev === next ? prev : next));
        };
        const schedule = () => {
            if (frame) return;
            frame = window.requestAnimationFrame(update);
        };
        schedule();
        root.addEventListener('scroll', schedule, { passive: true });
        window.addEventListener('resize', schedule);
        return () => {
            root.removeEventListener('scroll', schedule);
            window.removeEventListener('resize', schedule);
            if (frame) window.cancelAnimationFrame(frame);
        };
    }, [turns]);
    return idx;
}

function PlayChatChrome({
    narrative,
    worldName,
    worldConfig,
    userChar,
    userCharLabel = '',
    personaId = '',
    onRewindTurn,
    onBranchTurn,
    directStatEdit,
    fontMode,
    setFontMode,
    proseSize,
    setProseSize,
    smartBgm,
    setSmartBgm,
    setDirectStatEdit,
    isMuted,
    setIsMuted,
    tracks,
    currentTrack,
    setCurrentTrack,
    musicPlaybackActive,
    setMusicPlaybackActive,
    isDemoMode,
    sessionLabel = '',
    onMemoryHoverEngineTurn,
    savedSessions,
    loadSession,
    deleteSession,
    playMode: _playMode,
    setPlayTopTab: _setPlayTopTab,
    leftWingOpen,
    leftWingTab,
    setLeftWingOpen,
    setLeftWingTab,
    rightWingOpen,
    rightWingTab,
    setRightWingOpen,
    setRightWingTab,
    onOpenModelSettings,
    onOpenStudioCharacter,
    playBackgroundDataUrl = '',
    setPlayBackgroundDataUrl,
    onHelp = null,
    onFindOpen = null,
}) {
    const {
        turns,
        turnLog,
        turnCount,
        sessionId,
        characters,
        scene,
        sceneDisplay = '',
        chronoState,
        sessionPrefs,
        worldState,
        eventLog,
        lastDiagnostics: diagnostics,
        playRailHints,
        analystPending,
        loading,
        generating,
        patchCharacter,
        godEdit,
        chatMode = '',
        targetCharacterId = '',
        setSceneAndMirrorDraft: onSceneChange,
        setSceneDisplay: onSceneDisplayChange,
        setChronoAndMirrorDraft: onChronoChange,
        setSessionPrefs: onSessionPrefsChange,
    } = usePlaySession();
    const lockTime = Boolean(sessionPrefs?.lock_time);
    const lockLocation = Boolean(sessionPrefs?.lock_location);
    const locationPending = locationAnalystPending({
        loading,
        analystPending,
        lockLocation,
    });
    const timePending = timeAnalystPending({
        loading,
        analystPending,
        lockTime,
    });
    const pinsDisabled = loading || generating || analystPending;
    const trackSelectOptions = useMemo(() => playTrackSelectOptions(tracks), [tracks]);
    const [timelineOpen, setTimelineOpen] = useState(false);
    const [mobileAroundIndex, setMobileAroundIndex] = useState(true);
    const [loreAtlasMobilePane, setLoreAtlasMobilePane] = useState('menu');
    const narrowPlay = useNarrowLayout();
    const { notify } = useNotifications();

    const postPacingPrefs = useCallback(
        (patch) => {
            if (typeof onSessionPrefsChange !== 'function') return;
            fetch(`${API_BASE}/api/session/play_prefs`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify(patch),
            })
                .then(async (r) => {
                    const d = await r.json().catch(() => ({}));
                    if (!r.ok || (d.status && d.status !== 'ok')) {
                        notify(errorFromResponseBody(d, r.status) || 'Could not save', 'error');
                        return;
                    }
                    if (d.session_prefs) {
                        onSessionPrefsChange(d.session_prefs);
                    } else if (d.prefs) {
                        onSessionPrefsChange({ ...(sessionPrefs || {}), ...d.prefs });
                    }
                })
                .catch((err) => {
                    notify(describeApiError(err, 'Could not save'), 'error');
                });
        },
        [notify, onSessionPrefsChange, sessionPrefs],
    );

    const setSandboxEdits = useCallback((on) => {
        if (typeof setDirectStatEdit === 'function') setDirectStatEdit(on);
        persistDirectStatPref(on);
    }, [setDirectStatEdit]);

    const blurComposer = useCallback(() => {
        if (!narrowPlay || typeof document === 'undefined') return;
        const el = document.activeElement;
        if (el instanceof HTMLElement && el.closest('.input-zone')) el.blur();
    }, [narrowPlay]);

    const closePlayDrawers = useCallback(() => {
        setLeftWingOpen(false);
        setRightWingOpen(false);
    }, [setLeftWingOpen, setRightWingOpen]);

    const resetMobileSheetUi = useCallback(() => {
        setMobileAroundIndex(true);
        setLoreAtlasMobilePane('menu');
    }, []);

    const openMobileAround = useCallback(() => {
        blurComposer();
        setMobileAroundIndex(true);
        setRightWingOpen(false);
        setLeftWingOpen(true);
    }, [blurComposer, setLeftWingOpen, setRightWingOpen]);

    const backToMobileAroundIndex = useCallback(() => {
        setMobileAroundIndex(true);
        setLoreAtlasMobilePane('menu');
        setLeftWingOpen(true);
        setRightWingOpen(false);
    }, [setLeftWingOpen, setRightWingOpen]);

    const pickMobileAroundSection = useCallback(
        (entry) => {
            if (entry.action === 'find') {
                closePlayDrawers();
                onFindOpen?.();
                return;
            }
            if (entry.action === 'help') {
                closePlayDrawers();
                onHelp?.();
                return;
            }
            blurComposer();
            setMobileAroundIndex(false);
            setLoreAtlasMobilePane('menu');
            if (entry.wing === 'left') {
                setLeftWingTab(entry.tab);
                setRightWingOpen(false);
                setLeftWingOpen(true);
            } else {
                setRightWingTab(entry.tab);
                setLeftWingOpen(false);
                setRightWingOpen(true);
            }
        },
        [
            blurComposer,
            closePlayDrawers,
            onFindOpen,
            onHelp,
            setLeftWingOpen,
            setLeftWingTab,
            setRightWingOpen,
            setRightWingTab,
        ],
    );

    const selectLeft = (tab) => {
        blurComposer();
        if (narrowPlay) {
            if (leftWingOpen && leftWingTab === tab && !mobileAroundIndex) {
                setLeftWingOpen(false);
                setMobileAroundIndex(true);
                return;
            }
            setMobileAroundIndex(false);
            setLeftWingTab(tab);
            setRightWingOpen(false);
            setLeftWingOpen(true);
            return;
        }
        if (leftWingOpen && leftWingTab === tab) {
            setLeftWingOpen(false);
            return;
        }
        setLeftWingTab(tab);
        if (rightWingOpen && workspaceNeedsWingCollapse(true, true)) {
            setRightWingOpen(false);
        }
        setLeftWingOpen(true);
    };

    const selectRight = (tab) => {
        blurComposer();
        if (narrowPlay) {
            if (rightWingOpen && rightWingTab === tab && !mobileAroundIndex) {
                setRightWingOpen(false);
                setMobileAroundIndex(true);
                return;
            }
            setMobileAroundIndex(false);
            setRightWingTab(tab);
            setLeftWingOpen(false);
            setRightWingOpen(true);
            return;
        }
        if (rightWingOpen && rightWingTab === tab) {
            setRightWingOpen(false);
            return;
        }
        setRightWingTab(tab);
        if (leftWingOpen && workspaceNeedsWingCollapse(true, true)) {
            setLeftWingOpen(false);
        }
        setRightWingOpen(true);
    };

    useEffect(() => {
        if (!leftWingOpen || !rightWingOpen) return undefined;
        const onResize = () => {
            if (workspaceNeedsWingCollapse(leftWingOpen, rightWingOpen)) {
                setRightWingOpen(false);
            }
        };
        onResize();
        window.addEventListener('resize', onResize);
        return () => window.removeEventListener('resize', onResize);
    }, [leftWingOpen, rightWingOpen, setLeftWingOpen, setRightWingOpen]);

    const showLeftDrawer = narrowPlay ? leftWingOpen && !rightWingOpen : leftWingOpen;
    const showRightDrawer = narrowPlay ? rightWingOpen && !leftWingOpen : rightWingOpen;
    const mobileSheetOpen = narrowPlay && (leftWingOpen || rightWingOpen);
    const leftDrawerShowsIndex = narrowPlay && mobileAroundIndex && leftWingOpen && !rightWingOpen;

    const onDrawerSpringRest = useCallback(() => {
        if (!narrowPlay || leftWingOpen || rightWingOpen) return;
        resetMobileSheetUi();
    }, [narrowPlay, leftWingOpen, rightWingOpen, resetMobileSheetUi]);

    const sheetSwipe = useBottomSheetSwipe({
        enabled: narrowPlay,
        open: mobileSheetOpen,
        onDismiss: closePlayDrawers,
    });

    // Phone drawers are bottom sheets, so they slide on Y; desktop wings slide on X.
    // `.play-workspace` clips, so a phone sheet can slide alone — no opacity fade,
    // which keeps the moving layer cheap and reads as a real sheet.
    const drawerOpenT = narrowPlay ? 'translateY(0px)' : 'translateX(0px)';
    const leftClosedT = narrowPlay ? 'translateY(110%)' : `translateX(-${DRAWER_WIDTH}px)`;
    const rightClosedT = narrowPlay ? 'translateY(110%)' : `translateX(${DRAWER_WIDTH}px)`;
    const drawerConfig = narrowPlay ? SPRING_SHEET : SPRING_SNAPPY;

    const leftDrawerSpring = useSpring({
        transform: leftWingOpen ? drawerOpenT : leftClosedT,
        opacity: narrowPlay || leftWingOpen ? 1 : 0,
        config: drawerConfig,
        onRest: (result) => {
            if (result.finished && narrowPlay && !leftWingOpen) onDrawerSpringRest();
        },
    });

    const rightDrawerSpring = useSpring({
        transform: rightWingOpen ? drawerOpenT : rightClosedT,
        opacity: narrowPlay || rightWingOpen ? 1 : 0,
        config: drawerConfig,
        onRest: (result) => {
            if (result.finished && narrowPlay && !rightWingOpen) onDrawerSpringRest();
        },
    });

    const uiCfg = worldConfig?.ui_config || {};
    const resourceConfig = uiCfg.resources || [];
    const showCooldowns = uiCfg.show_cooldowns !== false;
    const showStatusEffects = uiCfg.show_status_effects !== false;
    const showTurnCounter = uiCfg.show_turn_counter !== false;
    const hpColor = sessionPrefs?.hp_color || 'var(--resource-hp)';
    const energyColor = sessionPrefs?.energy_color || 'var(--resource-energy)';
    const fallbackResources =
        resourceConfig.length > 0
            ? resourceConfig.map((r) => {
                  if (r.key === 'hp' && sessionPrefs?.hp_color) return { ...r, color: sessionPrefs.hp_color };
                  if (r.key === 'energy' && sessionPrefs?.energy_color) return { ...r, color: sessionPrefs.energy_color };
                  return r;
              })
            : (() => {
                  const math = worldConfig?.system_math || {};
                  const res = [];
                  if (math.health_stat)
                      res.push({ key: 'hp', display: math.health_stat, color: hpColor, max_key: 'max_hp' });
                  if (math.energy_stat)
                      res.push({
                          key: 'energy',
                          display: math.energy_stat,
                          color: energyColor,
                          max_key: 'max_energy',
                      });
                  return res;
              })();

    // Always keep meters mounted so layout does not jump; dim when full + out of combat.
    const cardResources = fallbackResources;

    const activeSpeakerKey = useMemo(() => {
        if (!Array.isArray(turns) || turns.length === 0) return '';
        const last = turns[turns.length - 1];
        if (!last) return '';
        if (last.role === 'user') {
            const playerName = String(userChar || '').trim();
            if (playerName) return resolveSpeakerKey(playerName, characters) || playerName.toLowerCase();
            return '';
        }
        const panels = Array.isArray(last.panels) ? last.panels : [];
        for (let i = panels.length - 1; i >= 0; i -= 1) {
            const p = panels[i];
            const type = String(p?.type || '').toLowerCase();
            if (type !== 'dialogue' && type !== 'thought') continue;
            const key = resolveSpeakerKey(p?.speaker, characters);
            if (key) return key;
        }
        return '';
    }, [turns, characters, userChar]);

    const cardIsActiveSpeaker = useCallback(
        (c) => {
            if (!activeSpeakerKey || !c) return false;
            const nameKey = resolveSpeakerKey(c.name, characters);
            if (nameKey && nameKey === activeSpeakerKey) return true;
            if (
                characterMatchesUserToken(c, userChar)
                || isPlayerCharacter(c, { userToken: userChar, personaId })
            ) {
                const playerKey = resolveSpeakerKey(userChar, characters) || String(userChar || '').trim().toLowerCase();
                return Boolean(playerKey && playerKey === activeSpeakerKey);
            }
            return false;
        },
        [activeSpeakerKey, characters, userChar, personaId],
    );

    // Brighten from the beat on screen. A global last response can still be
    // the previous take after combat ends or after a draft switch.
    const visibleTurnIdx = useOnScreenTurnIndex(turns);
    const onScreenDiagnostics = useMemo(
        () => diagnosticsForCombatChrome(turns, diagnostics, visibleTurnIdx),
        [turns, diagnostics, visibleTurnIdx],
    );
    const vitalsForceBright = useMemo(
        () => shouldShowCombatVitals(onScreenDiagnostics),
        [onScreenDiagnostics],
    );
    const liveCombatActive = useMemo(
        () => combatActiveFromDiagnostics(onScreenDiagnostics),
        [onScreenDiagnostics],
    );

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

    const loreHasPeople = loreEntries.some((e) => e.category === 'People');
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

    const jumpToLore = (entry) => {
        if (!entry) return;
        if (entry.category === 'People') setLoreSelPerson(entry);
        else setLoreSelWorld(entry);
    };

    const isCharacterDm = isCharacterDmSession(chatMode, worldName);
    const dmTargetId = String(targetCharacterId || '').trim().toLowerCase();

    const playerOpts = useMemo(
        () => ({ userToken: userChar, personaId }),
        [userChar, personaId],
    );

    const player = useMemo(() => {
        const rows = characters || [];
        if (isCharacterDm) {
            if (personaId) {
                const byPersona = rows.find((c) => characterMatchesUserToken(c, personaId));
                if (byPersona) return byPersona;
            }
            const byUser = rows.find((c) => isPlayerCharacter(c, playerOpts));
            if (byUser && !characterMatchesUserToken(byUser, dmTargetId)) return byUser;
            return rows.find((c) => !characterMatchesUserToken(c, dmTargetId) && isPlayerCharacter(c, playerOpts)) || null;
        }
        return rows.find((c) => isPlayerCharacter(c, playerOpts)) || null;
    }, [characters, isCharacterDm, personaId, playerOpts, dmTargetId]);

    const chapterTurns = Math.max(1, Number(sessionPrefs?.chapter_turns) || 20);
    const chaptersEnabled = sessionPrefs?.chapters_enabled === true;

    const rosterWithoutPlayer = useMemo(() => {
        const rows = characters || [];
        if (isCharacterDm && dmTargetId) {
            return rows.filter((c) => characterMatchesUserToken(c, dmTargetId));
        }
        return rows.filter((c) => {
            if (isPlayerCharacter(c, playerOpts)) return false;
            if (player) {
                const pid = String(player.character_id || player.char_key || '')
                    .trim()
                    .toLowerCase();
                const cid = String(c.character_id || c.char_key || '')
                    .trim()
                    .toLowerCase();
                if (pid && cid && pid === cid) return false;
                const pn = String(player.name || '').trim().toLowerCase();
                const cn = String(c.name || '').trim().toLowerCase();
                if (pn && cn && pn === cn) return false;
            }
            return true;
        });
    }, [characters, isCharacterDm, dmTargetId, player, playerOpts]);

    const SAMPLING_DEFAULTS = {
        narration_temperature: 0.75,
        decision_temperature: 0.15,
        failure_temperature: 0.25,
        top_p: 0.95,
    };
    const [prefsDraft, setPrefsDraft] = useState(SAMPLING_DEFAULTS);
    const [prefsSaved, setPrefsSaved] = useState(SAMPLING_DEFAULTS);
    const [samplingReady, setSamplingReady] = useState(false);
    const [samplingLoadError, setSamplingLoadError] = useState('');
    const [samplingReload, setSamplingReload] = useState(0);
    const samplingReadyRef = useRef(false);
    const [routingSummary, setRoutingSummary] = useState(null);
    const [streamNarration, setStreamNarration] = useState(() => loadStreamNarrationPref());
    const [sceneCharDetailName, setSceneCharDetailName] = useState(null);
    const [charDetailHost, setCharDetailHost] = useState(null);
    const [charModalOpen, setCharModalOpen] = useState(false);

    const samplingHonestyNote = useMemo(() => {
        const src = routingSummary?.live && typeof routingSummary.live === 'object'
            ? routingSummary.live
            : routingSummary;
        const primary = src?.narrator?.assignments?.[0];
        const provider = String(primary?.provider || '').toLowerCase();
        const model = String(primary?.model || '').toLowerCase();
        if (provider === 'anthropic') {
            return 'Anthropic does not send Top-P. Temperature still applies.';
        }
        if (
            provider === 'gemini'
            && (
                model.includes('gemini-3.6')
                || model.includes('gemini-3-6')
                || model.includes('gemini-3.5-flash-lite')
                || model.includes('gemini-3-5-flash-lite')
            )
        ) {
            return 'This Gemini model ignores temperature and Top-P.';
        }
        return '';
    }, [routingSummary]);

    const sceneRoster = useMemo(() => rosterWithoutPlayer || [], [rosterWithoutPlayer]);

    const charDetail = useMemo(() => {
        const name = String(sceneCharDetailName || '').trim();
        if (!name) return null;
        return (characters || []).find((c) => String(c?.name || '').trim() === name) || null;
    }, [sceneCharDetailName, characters]);

    const openCharacterDetail = useCallback(
        (character, host) => {
            const name = String(character?.name || '').trim();
            if (!name) return;
            setSceneCharDetailName(name);
            setCharDetailHost(host);
            if (host === 'left') {
                setLeftWingTab('social');
                setLeftWingOpen(true);
            } else if (host === 'right') {
                setRightWingTab('vitals');
                setRightWingOpen(true);
            }
        },
        [setLeftWingOpen, setLeftWingTab, setRightWingOpen, setRightWingTab],
    );

    const closeCharacterDetail = useCallback(() => {
        setSceneCharDetailName(null);
        setCharDetailHost(null);
        setCharModalOpen(false);
    }, []);

    const charDetailProps = useMemo(
        () => ({
            character: charDetail,
            isPlayer: charDetail ? isPlayerCharacter(charDetail, playerOpts) : false,
            worldName,
            resourceConfig: fallbackResources,
            showCooldowns,
            showStatusEffects,
            patchCharacter,
            godEdit,
            directStatEdit,
            userChar,
            personaId,
            systemMath: worldConfig?.system_math,
            refreshKey: turnCount,
            onExpand: charDetail ? () => setCharModalOpen(true) : undefined,
            statePending: analystPending,
            locationPending,
        }),
        [
            charDetail,
            playerOpts,
            worldName,
            fallbackResources,
            showCooldowns,
            showStatusEffects,
            patchCharacter,
            godEdit,
            directStatEdit,
            userChar,
            personaId,
            worldConfig?.system_math,
            turnCount,
            analystPending,
            locationPending,
        ],
    );

    const samplingPayload = useCallback((src) => {
        const out = {};
        for (const k of ['narration_temperature', 'decision_temperature', 'failure_temperature', 'top_p']) {
            if (src[k] !== undefined && src[k] !== null && !Number.isNaN(Number(src[k]))) {
                out[k] = src[k];
            }
        }
        return out;
    }, []);

    const mergeSamplingPrefs = useCallback((base, inf) => {
        if (!inf || typeof inf !== 'object') return base;
        return {
            narration_temperature: inf.narration_temperature ?? base.narration_temperature,
            decision_temperature: inf.decision_temperature ?? base.decision_temperature,
            failure_temperature: inf.failure_temperature ?? base.failure_temperature,
            top_p: inf.top_p ?? base.top_p,
        };
    }, []);

    useEffect(() => {
        if (rightWingTab !== 'settings' || !rightWingOpen) return undefined;
        let cancelled = false;
        fetch(`${API_BASE}/api/session_ui_prefs`)
            .then(async (r) => {
                const data = await r.json().catch(() => ({}));
                if (!r.ok || !data.inference || typeof data.inference !== 'object') {
                    throw new Error(errorFromResponseBody(data, r.status) || 'Could not load sampling prefs');
                }
                return data;
            })
            .then((d) => {
                if (cancelled) return;
                const merged = mergeSamplingPrefs(SAMPLING_DEFAULTS, d.inference);
                setPrefsDraft(merged);
                setPrefsSaved(merged);
                samplingReadyRef.current = true;
                setSamplingReady(true);
                setSamplingLoadError('');
                if (typeof d.inference.stream_narration === 'boolean') {
                    setStreamNarration(d.inference.stream_narration);
                    saveStreamNarrationPref(d.inference.stream_narration);
                }
            })
            .catch((err) => {
                if (cancelled) return;
                const msg = describeApiError(err, 'Could not load sampling prefs');
                setSamplingLoadError(msg);
                notify(msg, 'error');
            });
        fetch(`${API_BASE}/api/settings/models`)
            .then((r) => (r.ok ? r.json() : null))
            .then((data) => setRoutingSummary(data && typeof data === 'object' ? data : null))
            .catch(() => setRoutingSummary(null));
        return () => {
            cancelled = true;
        };
    }, [rightWingTab, rightWingOpen, mergeSamplingPrefs, notify, samplingReload]);

    const pushPrefs = useCallback(
        async (nextInf) => {
            if (!samplingReadyRef.current) {
                notify('Sampling prefs have not loaded', 'error');
                return false;
            }
            const payload = samplingPayload(nextInf);
            if (!Object.keys(payload).length) return false;
            try {
                const res = await fetch(`${API_BASE}/api/session_ui_prefs`, {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ inference: payload }),
                });
                if (!res.ok) {
                    const data = await res.json().catch(() => ({}));
                    notify(errorFromResponseBody(data, res.status) || 'Could not save sampling prefs', 'error');
                    return false;
                }
                return true;
            } catch (err) {
                notify(describeApiError(err, 'Could not save sampling prefs'), 'error');
                return false;
            }
        },
        [samplingPayload, notify],
    );

    const samplingDirty = useMemo(() => {
        const keys = ['narration_temperature', 'decision_temperature', 'failure_temperature', 'top_p'];
        return keys.some((k) => Number(prefsDraft[k]) !== Number(prefsSaved[k]));
    }, [prefsDraft, prefsSaved]);

    const patchPrefsDraft = useCallback((patch) => {
        setPrefsDraft((prev) => ({ ...prev, ...patch }));
    }, []);

    const applySamplingPrefs = useCallback(async () => {
        const ok = await pushPrefs(prefsDraft);
        if (!ok) return;
        setPrefsSaved({ ...prefsDraft });
        notify('Sampling prefs saved', 'success');
    }, [prefsDraft, pushPrefs, notify]);

    const setStreamNarrationEnabled = useCallback(async (enabled) => {
        const on = Boolean(enabled);
        const previous = streamNarration;
        setStreamNarration(on);
        saveStreamNarrationPref(on);
        try {
            const res = await fetch(`${API_BASE}/api/session_ui_prefs`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ inference: { stream_narration: on } }),
            });
            if (!res.ok) {
                const data = await res.json().catch(() => ({}));
                setStreamNarration(previous);
                saveStreamNarrationPref(previous);
                notify(errorFromResponseBody(data, res.status) || 'Could not save stream narration', 'error');
            }
        } catch (err) {
            setStreamNarration(previous);
            saveStreamNarrationPref(previous);
            notify(describeApiError(err, 'Could not save stream narration'), 'error');
        }
    }, [notify, streamNarration]);

    const renderMobileDrawerBack = () => (
        narrowPlay && !mobileAroundIndex ? (
            <GhostButton
                type="button"
                className="play-drawer-back"
                aria-label="Back to Around"
                title="Back"
                onClick={backToMobileAroundIndex}
            >
                <CaretLeft size={22} weight="bold" aria-hidden />
            </GhostButton>
        ) : null
    );

    return (
        <div className="play-workspace">
            <div className={`play-rail-dock${narrowPlay ? ' play-rail-dock--phone-hidden' : ''}`}>
            <aside className="play-rail play-rail--left glass specular-edge" aria-label="Story wing" data-et-tour="play-around-trigger">
                <div className="play-rail-icons" data-et-tour="play-rail-left">
                <RailIcon label="Cast in scene" shortLabel="Cast" active={leftWingOpen && leftWingTab === 'social'} highlight={!!playRailHints?.cast} onClick={() => selectLeft('social')}>
                    <UsersThree size={RAIL_ICON} aria-hidden />
                </RailIcon>
                <RailIcon
                    label="Layout and audio"
                    shortLabel="Look"
                    active={leftWingOpen && leftWingTab === 'ambiance'}
                    onClick={() => selectLeft('ambiance')}
                >
                    <Palette size={RAIL_ICON} aria-hidden />
                </RailIcon>
                <RailIcon
                    label="People, lore & setting"
                    shortLabel="Lore"
                    active={leftWingOpen && leftWingTab === 'atlas'}
                    onClick={() => selectLeft('atlas')}
                >
                    <Books size={RAIL_ICON} aria-hidden />
                </RailIcon>
                <RailIcon label="Hard rules" shortLabel="Rules" active={leftWingOpen && leftWingTab === 'hard-rules'} onClick={() => selectLeft('hard-rules')}>
                    <Gavel size={RAIL_ICON} aria-hidden />
                </RailIcon>
                <RailIcon label="Sandbox" shortLabel="God" active={leftWingOpen && leftWingTab === 'god'} onClick={() => selectLeft('god')}>
                    <Crown size={RAIL_ICON} aria-hidden />
                </RailIcon>
                </div>
            </aside>

            <aside className="play-rail play-rail--right right-rail glass specular-edge" aria-label="Engine wing" data-et-tour="play-around-trigger">
                <div className="play-rail-icons" data-et-tour="play-rail-right">
                <RailIcon label="Character, time & inventory" shortLabel="You" active={rightWingOpen && rightWingTab === 'vitals'} onClick={() => selectRight('vitals')}>
                    <Info size={RAIL_ICON} aria-hidden />
                </RailIcon>
                <RailIcon label="Past chats and history" shortLabel="Past" active={rightWingOpen && rightWingTab === 'history'} onClick={() => selectRight('history')}>
                    <ClockClockwise size={RAIL_ICON} aria-hidden />
                </RailIcon>
                <RailIcon label="Sampling" shortLabel="Sample" active={rightWingOpen && rightWingTab === 'settings'} onClick={() => selectRight('settings')}>
                    <Wrench size={RAIL_ICON} aria-hidden />
                </RailIcon>
                <RailIcon label="Diagnostics" shortLabel="Logs" active={rightWingOpen && rightWingTab === 'memory'} highlight={!!playRailHints?.diagnostics || analystPending} onClick={() => selectRight('memory')}>
                    <Lightbulb size={RAIL_ICON} aria-hidden />
                </RailIcon>
                </div>
            </aside>
            </div>

            <main className="play-narrative-stage" data-et-tour="play-stage">
                {narrowPlay ? (
                    <div className="play-around-bar">
                        <GhostButton
                            type="button"
                            className="play-around-trigger"
                            data-et-tour="play-around-trigger"
                            aria-label="Around this chat"
                            aria-expanded={leftWingOpen || rightWingOpen}
                            onClick={() => {
                                if (leftWingOpen || rightWingOpen) {
                                    if (mobileAroundIndex) closePlayDrawers();
                                    else backToMobileAroundIndex();
                                } else {
                                    openMobileAround();
                                }
                            }}
                        >
                            <List size={22} weight="bold" aria-hidden />
                            <span className="play-around-trigger__label">Around</span>
                        </GhostButton>
                    </div>
                ) : null}
                <div className="play-stage-inner">{narrative}</div>
            </main>

            {(leftWingOpen || rightWingOpen) ? (
                <button
                    type="button"
                    className="play-drawer-backdrop"
                    aria-label="Close panel"
                    onClick={closePlayDrawers}
                />
            ) : null}

            <animated.aside
                className="play-drawer play-drawer--dock-left glass specular-edge"
                aria-hidden={!showLeftDrawer && !leftWingOpen}
                style={{
                    ...leftDrawerSpring,
                    transform: narrowPlay && (showLeftDrawer || leftWingOpen)
                        ? to([leftDrawerSpring.transform, sheetSwipe.dragY], (t, y) => `${t} translateY(${y}px)`)
                        : leftDrawerSpring.transform,
                    pointerEvents: showLeftDrawer ? 'auto' : 'none',
                }}
            >
                    <div
                        className="play-drawer-inner"
                        data-et-tour="play-drawer-left"
                        {...(narrowPlay && mobileSheetOpen && showLeftDrawer ? sheetSwipe.bind : {})}
                    >
                        <header className="play-drawer-head">
                            {renderMobileDrawerBack()}
                            <h2 className="play-drawer-title">
                                {leftDrawerShowsIndex
                                    ? 'Around'
                                    : (
                                        <>
                                            {leftWingTab === 'social' && 'Cast'}
                                            {leftWingTab === 'god' && 'Sandbox'}
                                            {leftWingTab === 'atlas' && 'Lore'}
                                            {leftWingTab === 'ambiance' && 'Look'}
                                            {leftWingTab === 'hard-rules' && 'Rules'}
                                        </>
                                    )}
                            </h2>
                            <ModalCloseButton
                                className="play-drawer-close"
                                label="Close panel"
                                onClick={closePlayDrawers}
                            />
                        </header>
                        <div className="play-drawer-body">
                            {showLeftDrawer && leftDrawerShowsIndex ? (
                                <PlayMobileAroundIndex
                                    onPick={pickMobileAroundSection}
                                    highlights={{
                                        cast: playRailHints?.cast,
                                        diagnostics: playRailHints?.diagnostics || analystPending,
                                    }}
                                />
                            ) : null}
                            {showLeftDrawer && !leftDrawerShowsIndex && leftWingTab === 'social' && (
                                charDetail && charDetailHost === 'left' ? (
                                    <CharacterDetailPanel
                                        {...charDetailProps}
                                        onBack={closeCharacterDetail}
                                        backLabel="Cast"
                                    />
                                ) : (
                                <>
                                    {isDemoMode ? (
                                        <div className="wing-cast-tools">
                                            <span className="hud-demo-pill">demo</span>
                                        </div>
                                    ) : null}
                                    <div className="wing-char-stack">
                                        {sceneRoster.length === 0 && (
                                            <p className="hud-no-chars">No one in scene.</p>
                                        )}
                                        {sceneRoster.map((c, i) => (
                                            <CharacterCard
                                                key={`${c.name}-${i}`}
                                                character={c}
                                                worldName={worldName}
                                                resourceConfig={cardResources}
                                                showCooldowns={showCooldowns}
                                                showStatusEffects={showStatusEffects}
                                                showInventory
                                                showPreview={false}
                                                showLocation={false}
                                                sceneLocation={scene}
                                                index={i}
                                                onPatch={directStatEdit ? patchCharacter : undefined}
                                                godMode={!!directStatEdit && !!patchCharacter}
                                                userCharacterName={userChar}
                                                personaId={personaId}
                                                systemMath={worldConfig?.system_math}
                                                compact
                                                vitalsForceBright={vitalsForceBright}
                                                isActiveSpeaker={cardIsActiveSpeaker(c)}
                                                onSelect={(c) => openCharacterDetail(c, 'left')}
                                                statePending={analystPending}
                                                locationPending={locationPending}
                                            />
                                        ))}
                                    </div>
                                    <StoryPeople refreshKey={`${turnCount}-${analystPending}`} />
                                    <StorylineList refreshKey={`${turnCount}-${analystPending}`} />
                                </>
                                )
                            )}
                            {showLeftDrawer && !leftDrawerShowsIndex && leftWingTab === 'god' && (
                                <GodModePanel
                                    characters={characters}
                                    scene={scene}
                                    godEdit={godEdit}
                                    onNotify={notify}
                                    editsOn={!!directStatEdit}
                                    onEditsChange={setSandboxEdits}
                                    liveWeather={sessionPrefs?.weather || ''}
                                    liveCombat={liveCombatActive}
                                />
                            )}
                            {showLeftDrawer && !leftDrawerShowsIndex && leftWingTab === 'atlas' && narrowPlay ? (
                                <div className="wing-atlas-mobile">
                                    {loreAtlasMobilePane === 'menu' ? (
                                        <ul className="play-around-index__list">
                                            <li>
                                                <GhostButton
                                                    type="button"
                                                    className="play-around-index__row"
                                                    onClick={() => setLoreAtlasMobilePane('people')}
                                                >
                                                    People
                                                </GhostButton>
                                            </li>
                                            <li>
                                                <GhostButton
                                                    type="button"
                                                    className="play-around-index__row"
                                                    onClick={() => setLoreAtlasMobilePane('world')}
                                                >
                                                    World &amp; lore
                                                </GhostButton>
                                            </li>
                                        </ul>
                                    ) : null}
                                    {loreAtlasMobilePane === 'people' || loreAtlasMobilePane === 'person' ? (
                                        <>
                                            {loreAtlasMobilePane === 'people' ? (
                                                <>
                                                    <GhostButton
                                                        type="button"
                                                        className="play-drawer-back play-drawer-back--inline"
                                                        onClick={() => setLoreAtlasMobilePane('menu')}
                                                    >
                                                        <CaretLeft size={18} aria-hidden /> Categories
                                                    </GhostButton>
                                                    <input
                                                        className="wing-search"
                                                        placeholder="Search people…"
                                                        value={lorePeopleQuery}
                                                        onChange={(e) => setLorePeopleQuery(e.target.value)}
                                                        aria-label="Search people"
                                                    />
                                                    <ul className="wing-lore-list wing-lore-list--mobile">
                                                        {lorePeopleFiltered.map((e) => (
                                                            <li key={e.id}>
                                                                <GhostButton
                                                                    type="button"
                                                                    className="wing-lore-item"
                                                                    onClick={() => {
                                                                        setLoreSelPerson(e);
                                                                        setLoreAtlasMobilePane('person');
                                                                    }}
                                                                >
                                                                    <span className="wing-lore-name">{e.title}</span>
                                                                    {e.category ? (
                                                                        <span className="wing-lore-cat">{e.category}</span>
                                                                    ) : null}
                                                                </GhostButton>
                                                            </li>
                                                        ))}
                                                    </ul>
                                                </>
                                            ) : (
                                                <>
                                                    <GhostButton
                                                        type="button"
                                                        className="play-drawer-back play-drawer-back--inline"
                                                        onClick={() => setLoreAtlasMobilePane('people')}
                                                    >
                                                        <CaretLeft size={18} aria-hidden /> People
                                                    </GhostButton>
                                                    {loreSelPerson ? (
                                                        <div className="wing-lore-detail wing-lore-detail--mobile">
                                                            <div className="wing-lore-detail-h">{loreSelPerson.title}</div>
                                                            <div className="wing-lore-detail-meta">{loreSelPerson.category}</div>
                                                            <LoreEntryBody
                                                                text={loreSelPerson.body}
                                                                entries={loreEntries}
                                                                onJump={jumpToLore}
                                                            />
                                                        </div>
                                                    ) : null}
                                                </>
                                            )}
                                        </>
                                    ) : null}
                                    {loreAtlasMobilePane === 'world' || loreAtlasMobilePane === 'worldEntry' ? (
                                        <>
                                            {loreAtlasMobilePane === 'world' ? (
                                                <>
                                                    <GhostButton
                                                        type="button"
                                                        className="play-drawer-back play-drawer-back--inline"
                                                        onClick={() => setLoreAtlasMobilePane('menu')}
                                                    >
                                                        <CaretLeft size={18} aria-hidden /> Categories
                                                    </GhostButton>
                                                    <input
                                                        className="wing-search"
                                                        placeholder="Search world, locations, lore…"
                                                        value={loreWorldQuery}
                                                        onChange={(e) => setLoreWorldQuery(e.target.value)}
                                                        aria-label="Search world and lore"
                                                    />
                                                    <ul className="wing-lore-list wing-lore-list--mobile">
                                                        {loreWorldFiltered.map((e) => (
                                                            <li key={e.id}>
                                                                <GhostButton
                                                                    type="button"
                                                                    className="wing-lore-item"
                                                                    onClick={() => {
                                                                        setLoreSelWorld(e);
                                                                        setLoreAtlasMobilePane('worldEntry');
                                                                    }}
                                                                >
                                                                    <span className="wing-lore-name">{e.title}</span>
                                                                    {e.category ? (
                                                                        <span className="wing-lore-cat">{e.category}</span>
                                                                    ) : null}
                                                                </GhostButton>
                                                            </li>
                                                        ))}
                                                    </ul>
                                                </>
                                            ) : (
                                                <>
                                                    <GhostButton
                                                        type="button"
                                                        className="play-drawer-back play-drawer-back--inline"
                                                        onClick={() => setLoreAtlasMobilePane('world')}
                                                    >
                                                        <CaretLeft size={18} aria-hidden /> World &amp; lore
                                                    </GhostButton>
                                                    {loreSelWorld ? (
                                                        <div className="wing-lore-detail wing-lore-detail--mobile">
                                                            <div className="wing-lore-detail-h">{loreSelWorld.title}</div>
                                                            <div className="wing-lore-detail-meta">{loreSelWorld.category}</div>
                                                            <LoreEntryBody
                                                                text={loreSelWorld.body}
                                                                entries={loreEntries}
                                                                onJump={jumpToLore}
                                                            />
                                                        </div>
                                                    ) : null}
                                                </>
                                            )}
                                        </>
                                    ) : null}
                                </div>
                            ) : null}
                            {showLeftDrawer && !leftDrawerShowsIndex && leftWingTab === 'atlas' && !narrowPlay ? (
                                <div className="wing-atlas-duo">
                                    {/* Lore filed under People. Characters have the Cast panel. */}
                                    {loreHasPeople ? (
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
                                                                {e.category ? <span className="wing-lore-cat">{e.category}</span> : null}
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
                                                        <LoreEntryBody text={loreSelPerson.body} entries={loreEntries} onJump={jumpToLore} />
                                                    </>
                                                ) : (
                                                    <p className="wing-muted">Select a person.</p>
                                                )}
                                            </div>
                                        </div>
                                    </section>
                                    ) : null}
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
                                                                <span className="wing-lore-name">{e.title}</span>
                                                                {e.category ? <span className="wing-lore-cat">{e.category}</span> : null}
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
                                                        <LoreEntryBody text={loreSelWorld.body} entries={loreEntries} onJump={jumpToLore} />
                                                    </>
                                                ) : (
                                                    <p className="wing-muted">Select a lore entry.</p>
                                                )}
                                            </div>
                                        </div>
                                    </section>
                                </div>
                            ) : null}
                            {showLeftDrawer && !leftDrawerShowsIndex && leftWingTab === 'ambiance' && narrowPlay ? (
                                <SessionCustomization
                                    phoneLookOnly
                                    scene={scene}
                                    chronoState={chronoState}
                                    sessionPrefs={sessionPrefs}
                                    turnCount={turnCount}
                                    onSceneChange={onSceneChange}
                                    onSceneDisplayChange={onSceneDisplayChange}
                                    onChronoChange={onChronoChange}
                                    onSessionPrefsChange={onSessionPrefsChange}
                                    characters={characters}
                                />
                            ) : null}
                            {showLeftDrawer && !leftDrawerShowsIndex && leftWingTab === 'ambiance' && !narrowPlay ? (
                                <WingAccordion defaultOpenId="layout">
                                    <WingSection id="layout" title="Layout & look" defaultOpen>
                                    <div className="hud-look">
                                        <div className="hud-look-row">
                                            <GhostButton
                                                type="button"
                                                className="hud-look-btn et-btn--sm"
                                                onClick={() => setFontMode(fontMode === 'themed' ? 'neutral' : 'themed')}
                                                title="Typography"
                                            >
                                                {fontMode === 'themed' ? 'Themed type' : 'Clean type'}
                                            </GhostButton>
                                            {typeof setProseSize === 'function' ? (
                                                <GhostButton
                                                    type="button"
                                                    className="hud-look-btn et-btn--sm"
                                                    onClick={() => {
                                                        const vals = (PROSE_SIZES || []).map((o) => o.value);
                                                        const i = Math.max(0, vals.indexOf(proseSize));
                                                        setProseSize(vals[(i + 1) % Math.max(vals.length, 1)] || 'md');
                                                    }}
                                                    title="Prose size"
                                                >
                                                    Prose: {proseSize || 'md'}
                                                </GhostButton>
                                            ) : null}
                                        </div>
                                    </div>
                                    <div className="hud-look" style={{ marginTop: '0.75rem' }}>
                                        <div className="hud-look-row">
                                            {typeof setSmartBgm === 'function' ? (
                                                <GhostButton
                                                    type="button"
                                                    className="hud-look-btn et-btn--sm"
                                                    onClick={() => setSmartBgm(!smartBgm)}
                                                    aria-pressed={!!smartBgm}
                                                >
                                                    Smart BGM: {smartBgm ? 'On' : 'Off'}
                                                </GhostButton>
                                            ) : null}
                                        </div>
                                    </div>
                                    </WingSection>
                                    <WingSection id="sound" title="Sound & music">
                                    <div className="hud-audio">
                                        <div className="hud-audio-row">
                                            <GhostButton
                                                type="button"
                                                className="hud-icon-btn et-btn--sm et-btn--icon"
                                                onClick={() => setMusicPlaybackActive(!musicPlaybackActive)}
                                                title={musicPlaybackActive ? 'Pause background music' : 'Play background music'}
                                                aria-label={musicPlaybackActive ? 'Pause background music' : 'Play background music'}
                                                aria-pressed={musicPlaybackActive}
                                            >
                                                {musicPlaybackActive ? (
                                                    <Icons.Pause className="hud-audio-glyph" aria-hidden />
                                                ) : (
                                                    <Icons.Play className="hud-audio-glyph" aria-hidden />
                                                )}
                                            </GhostButton>
                                            <GhostButton type="button" className="hud-icon-btn et-btn--sm" onClick={() => setIsMuted(!isMuted)}>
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
                                            <p className="hud-muted">No tracks.</p>
                                        )}
                                    </div>
                                    </WingSection>
                                    <SessionCustomization
                                        scene={scene}
                                        chronoState={chronoState}
                                        sessionPrefs={sessionPrefs}
                                        turnCount={turnCount}
                                        onSceneChange={onSceneChange}
                                        onSceneDisplayChange={onSceneDisplayChange}
                                        onChronoChange={onChronoChange}
                                        onSessionPrefsChange={onSessionPrefsChange}
                                        playBackgroundDataUrl={playBackgroundDataUrl}
                                        setPlayBackgroundDataUrl={setPlayBackgroundDataUrl}
                                        characters={characters}
                                    />
                                </WingAccordion>
                            ) : null}
                            {showLeftDrawer && !leftDrawerShowsIndex && leftWingTab === 'hard-rules' && (
                                <PlaySessionRulesScroll apiBase={API_BASE} worldName={worldName} characters={characters} />
                            )}
                        </div>
                    </div>
            </animated.aside>

            <animated.aside
                className="play-drawer play-drawer--dock-right glass specular-edge"
                aria-hidden={!showRightDrawer && !rightWingOpen}
                style={{
                    ...rightDrawerSpring,
                    transform: narrowPlay && (showRightDrawer || rightWingOpen)
                        ? to([rightDrawerSpring.transform, sheetSwipe.dragY], (t, y) => `${t} translateY(${y}px)`)
                        : rightDrawerSpring.transform,
                    pointerEvents: showRightDrawer ? 'auto' : 'none',
                }}
            >
                    <div
                        className="play-drawer-inner"
                        {...(narrowPlay && mobileSheetOpen && showRightDrawer ? sheetSwipe.bind : {})}
                    >
                        <header className="play-drawer-head">
                            {renderMobileDrawerBack()}
                            <h2 className="play-drawer-title">
                                {playAroundTitle('right', rightWingTab)}
                            </h2>
                            <ModalCloseButton
                                className="play-drawer-close"
                                label="Close panel"
                                onClick={closePlayDrawers}
                            />
                        </header>
                        <div className="play-drawer-body">
                            {showRightDrawer && rightWingTab === 'history' && (() => {
                                    const persistedIds = new Set(
                                        (savedSessions || []).map((s) => s.session_id).filter(Boolean),
                                    );
                                    let sessions = [...(savedSessions || [])];
                                    if (sessionId && !persistedIds.has(sessionId)) {
                                        sessions.unshift({
                                            session_id: sessionId,
                                            label: sessionLabel || scene || sessionId,
                                            scene: scene || '',
                                            world: worldName || '',
                                            turn_log_count: turnCount,
                                            turn_count: turnCount,
                                            updated_at: new Date().toISOString(),
                                            _unsaved: true,
                                        });
                                    }

                                    const sesById = Object.fromEntries(sessions.map((s) => [s.session_id, s]));
                                    const sortSessions = (list) =>
                                        [...list].sort((a, b) =>
                                            String(b.updated_at || b.created_at || '').localeCompare(
                                                String(a.updated_at || a.created_at || ''),
                                            ),
                                        );

                                    const getLineageRoot = (sid) => {
                                        let cur = sid;
                                        const seen = new Set();
                                        while (cur && sesById[cur]?.parent_session_id && !seen.has(cur)) {
                                            seen.add(cur);
                                            cur = sesById[cur].parent_session_id;
                                        }
                                        return cur;
                                    };

                                    const lineageRoot = sessionId ? getLineageRoot(sessionId) : null;
                                    const lineageIds = new Set();
                                    if (lineageRoot) {
                                        const collectLineage = (parentId) => {
                                            lineageIds.add(parentId);
                                            sessions.forEach((s) => {
                                                if (s.parent_session_id === parentId) collectLineage(s.session_id);
                                            });
                                        };
                                        collectLineage(lineageRoot);
                                    }

                                    const otherSessions = sortSessions(
                                        sessions.filter((s) => !lineageIds.has(s.session_id)),
                                    );

                                    const renderSessionRow = (s) => {
                                        const isActive = s.session_id === sessionId;
                                        const turns = s.turn_log_count ?? s.turn_count ?? '-';
                                        const branchNote =
                                            s.branch_point_turn != null
                                                ? `branch @ T${s.branch_point_turn}`
                                                : '';
                                        const title = s.label || s.scene || s.session_id;
                                        const worldLabel = s.world || worldName;
                                        return (
                                            <li
                                                key={s.session_id}
                                                className={`wing-session-row${isActive ? ' wing-session-row--active' : ''}`}
                                            >
                                                <div className="wing-session-main">
                                                    <GhostButton
                                                        type="button"
                                                        className="wing-session-load"
                                                        onClick={() => loadSession(s.session_id)}
                                                        title={title}
                                                    >
                                                        {title}
                                                    </GhostButton>
                                                    <div className="wing-session-meta">
                                                        {worldLabel ? (
                                                            <span className="wing-meta-chip">{worldLabel}</span>
                                                        ) : null}
                                                        <span className="wing-meta-chip">{turns} turns</span>
                                                        {branchNote ? (
                                                            <span className="wing-meta-chip wing-meta-chip--branch">
                                                                {branchNote}
                                                            </span>
                                                        ) : null}
                                                    </div>
                                                </div>
                                                {!s._unsaved ? (
                                                    <GhostButton
                                                        type="button"
                                                        className="wing-session-del"
                                                        onClick={() => deleteSession(s.session_id)}
                                                        title="Delete"
                                                        aria-label={`Delete ${title}`}
                                                    >
                                                        ×
                                                    </GhostButton>
                                                ) : null}
                                            </li>
                                        );
                                    };

                                    return (
                                        <>
                                            <div className="wing-sessions-block">
                                                <div className="wing-past-launch">
                                                    <PrimaryButton
                                                        type="button"
                                                        onClick={() => setTimelineOpen(true)}
                                                    >
                                                        Open timeline
                                                    </PrimaryButton>
                                                </div>

                                                {otherSessions.length > 0 ? (
                                                    <details className="wing-other-sessions">
                                                        <summary className="wing-other-sessions__summary">
                                                            Other saved chats ({otherSessions.length})
                                                        </summary>
                                                        <ul className="wing-session-list">
                                                            {otherSessions.slice(0, 40).map(renderSessionRow)}
                                                        </ul>
                                                    </details>
                                                ) : null}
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
                                    );
                                })()}

                            {showRightDrawer && rightWingTab === 'vitals' && (
                                charDetail && charDetailHost === 'right' ? (
                                    <CharacterDetailPanel
                                        {...charDetailProps}
                                        onBack={closeCharacterDetail}
                                        backLabel="Character"
                                    />
                                ) : (
                                <>
                                    <div className="wing-vitals-stack">
                                    {!player && <p className="wing-muted">No player character in scene.</p>}
                                    {player && (
                                        <div className="wing-vitals-card">
                                            <CharacterCard
                                                character={player}
                                                worldName={worldName}
                                                resourceConfig={cardResources}
                                                showCooldowns={showCooldowns}
                                                showStatusEffects={showStatusEffects}
                                                showInventory
                                                showEmptyInventory
                                                showEmptyStatus
                                                showPreview={false}
                                                showLocation={false}
                                                sceneLocation={scene}
                                                inventoryMaxVisible={8}
                                                index={0}
                                                onPatch={directStatEdit ? patchCharacter : undefined}
                                                godMode={!!directStatEdit && !!patchCharacter}
                                                userCharacterName={userChar}
                                                personaId={personaId}
                                                systemMath={worldConfig?.system_math}
                                                compact
                                                vitalsForceBright={vitalsForceBright}
                                                isActiveSpeaker={cardIsActiveSpeaker(player)}
                                                onSelect={(c) => openCharacterDetail(c, 'right')}
                                                statePending={analystPending}
                                                locationPending={locationPending}
                                            />
                                        </div>
                                    )}
                                    <ChronoLiveBlock
                                        chronoState={chronoState}
                                        scene={scene}
                                        sceneDisplay={sceneDisplay}
                                        sessionPrefs={sessionPrefs}
                                        placement="top"
                                        turnCount={chaptersEnabled || showTurnCounter ? turnCount : null}
                                        chaptersEnabled={chaptersEnabled}
                                        chapterTurns={chapterTurns}
                                        chapterNames={sessionPrefs?.chapter_names}
                                        locationPending={locationPending}
                                        timePending={timePending}
                                        pinsDisabled={pinsDisabled}
                                        editsOn={!!directStatEdit}
                                        onSessionPrefsChange={onSessionPrefsChange}
                                        onChronoChange={onChronoChange}
                                        onSceneChange={onSceneChange}
                                        onSceneDisplayChange={onSceneDisplayChange}
                                    />
                                    </div>
                                </>
                                )
                            )}
                            {showRightDrawer && rightWingTab === 'memory' && (
                                <AnalystLogs
                                    diagnostics={diagnostics}
                                    characters={characters}
                                    worldName={worldName}
                                    onOpenStudioCharacter={onOpenStudioCharacter}
                                    pending={analystPending}
                                />
                            )}
                            {showRightDrawer && rightWingTab === 'settings' && (
                                <>
                                    {onOpenModelSettings && isHostBrowser() ? (
                                        <GhostButton
                                            type="button"
                                            className="wing-linkish wing-inference-open-settings"
                                            onClick={onOpenModelSettings}
                                        >
                                            Open model settings
                                        </GhostButton>
                                    ) : null}
                                    {!isHostBrowser() ? (
                                        <p className="wing-muted wing-inference-host-note">
                                            Model routes and keys are set on the computer running the engine.
                                        </p>
                                    ) : null}
                                    {routingSummary ? (
                                        <div className="wing-routing-summary" aria-label="Active model routes">
                                            <div className="wing-subhead">Active routes</div>
                                            <ul className="wing-routing-list">
                                                {[
                                                    ['narrator', 'Narration'],
                                                    ['intent', 'NPC decisions'],
                                                    ['referee', 'Referee'],
                                                ].map(([task, label]) => {
                                                    const src = routingSummary.live && typeof routingSummary.live === 'object'
                                                        ? routingSummary.live
                                                        : routingSummary;
                                                    const chain = src[task];
                                                    const primary = chain?.assignments?.[0];
                                                    const prov = primary?.provider === 'ollama' ? 'local' : primary?.provider;
                                                    const line = primary
                                                        ? `${prov || '?'} / ${primary.model || '?'}`
                                                        : '-';
                                                    return (
                                                        <li key={task} className="wing-routing-row">
                                                            <span className="wing-routing-task">{label}</span>
                                                            <span className="wing-routing-model font-mono">{line}</span>
                                                        </li>
                                                    );
                                                })}
                                            </ul>
                                        </div>
                                    ) : (
                                        <p className="wing-muted">Loading routes…</p>
                                    )}

                                    <>
                                    <section className="wing-custom-section">
                                        <div className="hud-audio-label">Narration pacing</div>
                                        <div className="wing-custom-row wing-pacing-row">
                                            <GhostButton
                                                type="button"
                                                className="et-btn--sm"
                                                aria-label="Shorter prose"
                                                onClick={() =>
                                                    postPacingPrefs({
                                                        narration_verbosity: stepPref(
                                                            sessionPrefs?.narration_verbosity,
                                                            PROSE_STEP,
                                                            -1,
                                                        ),
                                                    })
                                                }
                                            >
                                                −
                                            </GhostButton>
                                            <CustomSelect
                                                className="wing-pacing-select"
                                                value={sessionPrefs?.narration_verbosity || 'normal'}
                                                onChange={(v) => postPacingPrefs({ narration_verbosity: v })}
                                                options={NARRATION_PROSE_OPTIONS}
                                            />
                                            <GhostButton
                                                type="button"
                                                className="et-btn--sm"
                                                aria-label="Longer prose"
                                                onClick={() =>
                                                    postPacingPrefs({
                                                        narration_verbosity: stepPref(
                                                            sessionPrefs?.narration_verbosity,
                                                            PROSE_STEP,
                                                            1,
                                                        ),
                                                    })
                                                }
                                            >
                                                +
                                            </GhostButton>
                                        </div>
                                        <div className="wing-custom-row wing-pacing-row">
                                            <GhostButton
                                                type="button"
                                                className="et-btn--sm"
                                                aria-label="Fewer speaking NPCs"
                                                onClick={() =>
                                                    postPacingPrefs({
                                                        narration_cast: stepPref(
                                                            sessionPrefs?.narration_cast,
                                                            CAST_STEP,
                                                            -1,
                                                        ),
                                                    })
                                                }
                                            >
                                                −
                                            </GhostButton>
                                            <CustomSelect
                                                className="wing-pacing-select"
                                                value={sessionPrefs?.narration_cast || 'focused'}
                                                onChange={(v) => postPacingPrefs({ narration_cast: v })}
                                                options={NARRATION_CAST_OPTIONS}
                                            />
                                            <GhostButton
                                                type="button"
                                                className="et-btn--sm"
                                                aria-label="More speaking NPCs"
                                                onClick={() =>
                                                    postPacingPrefs({
                                                        narration_cast: stepPref(
                                                            sessionPrefs?.narration_cast,
                                                            CAST_STEP,
                                                            1,
                                                        ),
                                                    })
                                                }
                                            >
                                                +
                                            </GhostButton>
                                        </div>
                                    </section>
                                    <section className="wing-custom-section">
                                    <label className="wing-set-toggle">
                                        <input
                                            type="checkbox"
                                            checked={streamNarration}
                                            onChange={(e) => setStreamNarrationEnabled(e.target.checked)}
                                        />
                                        <span>Stream narration as it generates</span>
                                    </label>
                                    </section>
                                    <section className="wing-custom-section wing-sampling-sliders">
                                    {samplingLoadError ? (
                                        <div role="alert">
                                            <p className="wing-custom-hint">{samplingLoadError}</p>
                                            <GhostButton
                                                type="button"
                                                className="wing-custom-apply et-btn--sm"
                                                onClick={() => setSamplingReload((n) => n + 1)}
                                            >
                                                Retry
                                            </GhostButton>
                                        </div>
                                    ) : null}

                                    <label className="wing-set-label">
                                        Narration temperature{' '}
                                        <span className="wing-val">{prefsDraft.narration_temperature}</span>
                                    </label>
                                    <input
                                        type="range"
                                        min={0}
                                        max={1.2}
                                        step={0.05}
                                        value={prefsDraft.narration_temperature ?? 0.75}
                                        disabled={!samplingReady}
                                        onChange={(e) =>
                                            patchPrefsDraft({ narration_temperature: parseFloat(e.target.value) })
                                        }
                                    />
                                    <label className="wing-set-label">
                                        Decision temperature{' '}
                                        <span className="wing-val">{prefsDraft.decision_temperature}</span>
                                    </label>
                                    <input
                                        type="range"
                                        min={0}
                                        max={0.8}
                                        step={0.05}
                                        value={prefsDraft.decision_temperature ?? 0.15}
                                        disabled={!samplingReady}
                                        onChange={(e) =>
                                            patchPrefsDraft({ decision_temperature: parseFloat(e.target.value) })
                                        }
                                    />
                                    <label className="wing-set-label">
                                        Failure-path temperature{' '}
                                        <span className="wing-val">{prefsDraft.failure_temperature}</span>
                                    </label>
                                    <input
                                        type="range"
                                        min={0}
                                        max={0.8}
                                        step={0.05}
                                        value={prefsDraft.failure_temperature ?? 0.25}
                                        disabled={!samplingReady}
                                        onChange={(e) =>
                                            patchPrefsDraft({ failure_temperature: parseFloat(e.target.value) })
                                        }
                                    />
                                    <label className="wing-set-label">
                                        Top-P <span className="wing-val">{prefsDraft.top_p}</span>
                                    </label>
                                    <input
                                        type="range"
                                        min={0.05}
                                        max={1}
                                        step={0.05}
                                        value={prefsDraft.top_p ?? 0.95}
                                        disabled={!samplingReady}
                                        onChange={(e) => patchPrefsDraft({ top_p: parseFloat(e.target.value) })}
                                    />
                                    {samplingHonestyNote ? (
                                        <p className="wing-muted wing-sampling-honesty">{samplingHonestyNote}</p>
                                    ) : null}
                                    <div className="wing-custom-row">
                                        <GhostButton
                                            type="button"
                                            className="wing-custom-apply et-btn--sm"
                                            onClick={applySamplingPrefs}
                                            disabled={!samplingReady || !samplingDirty}
                                        >
                                            Apply sampling
                                        </GhostButton>
                                    </div>
                                    </section>
                                    </>

                                </>
                            )}
                        </div>
                    </div>
            </animated.aside>
            <CharacterDetailModal
                open={charModalOpen && !!charDetail}
                onClose={() => setCharModalOpen(false)}
                character={charDetail}
                isPlayer={charDetail ? isPlayerCharacter(charDetail, playerOpts) : false}
                worldName={worldName}
                resourceConfig={fallbackResources}
                showCooldowns={showCooldowns}
                showStatusEffects={showStatusEffects}
                patchCharacter={patchCharacter}
                godEdit={godEdit}
                directStatEdit={directStatEdit}
                systemMath={worldConfig?.system_math}
                refreshKey={turnCount}
                statePending={analystPending}
                locationPending={locationPending}
            />
            <TimelineModal
                open={timelineOpen}
                onClose={() => setTimelineOpen(false)}
                sessionId={sessionId}
                loadSession={loadSession}
                onRewindTurn={onRewindTurn}
                onBranchTurn={onBranchTurn}
                refreshKey={turnCount}
                characters={characters}
                userChar={userChar}
                userCharLabel={userCharLabel}
                worldName={worldName}
                chatMode={chatMode}
                personaId={personaId}
                targetCharacterId={targetCharacterId}
            />
        </div>
    );
}

export default memo(PlayChatChrome);
