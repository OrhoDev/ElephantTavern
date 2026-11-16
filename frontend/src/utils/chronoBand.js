/** Time-of-day bands. Must match `engine/chrono_bands.py` CHRONO_BANDS. */
export const CHRONO_DOW_FULL = [
    'Sunday',
    'Monday',
    'Tuesday',
    'Wednesday',
    'Thursday',
    'Friday',
    'Saturday',
];

const DAY_MINUTES = 24 * 60;

/** Ordered band starts — keep aligned with engine/chrono_bands.py */
const CHRONO_BAND_STARTS = [
    { start: 0, label: 'Late Night' },
    { start: 300, label: 'Dawn' },
    { start: 420, label: 'Morning' },
    { start: 660, label: 'Midday' },
    { start: 840, label: 'Afternoon' },
    { start: 1020, label: 'Dusk' },
    { start: 1080, label: 'Evening' },
    { start: 1200, label: 'Night' },
];

/** Public band list for pickers (label + start minutes). */
export const CHRONO_BANDS = CHRONO_BAND_STARTS;

export function clampChronoMinutes(minutes) {
    const n = Number(minutes);
    if (!Number.isFinite(n)) return 0;
    const wrapped = ((Math.trunc(n) % DAY_MINUTES) + DAY_MINUTES) % DAY_MINUTES;
    return Math.max(0, Math.min(DAY_MINUTES - 1, wrapped));
}

export function chronoBandFromMinutes(minutes) {
    const m = clampChronoMinutes(minutes);
    let label = CHRONO_BAND_STARTS[0].label;
    for (const band of CHRONO_BAND_STARTS) {
        if (m >= band.start) label = band.label;
    }
    return label;
}

/** Start-of-band minutes for a band label, or null if unknown. */
export function minutesForChronoBand(label) {
    const want = String(label || '').trim().toLowerCase();
    if (!want) return null;
    const hit = CHRONO_BAND_STARTS.find((b) => b.label.toLowerCase() === want);
    return hit ? hit.start : null;
}

export function chronoWeekdayIndex(day, startWeekday = 0) {
    const d = Math.max(1, Number(day) || 1);
    const start = ((Number(startWeekday) || 0) % 7 + 7) % 7;
    return (start + d - 1) % 7;
}

export function chronoWeekdayLabel(day, startWeekday = 0) {
    return CHRONO_DOW_FULL[chronoWeekdayIndex(day, startWeekday)];
}

/** Weekday of story-day 1 so `storyDay` lands on `sceneWeekday` (0=Sunday). */
export function startWeekdayAnchor(sceneWeekday, storyDay = 1) {
    const dow = ((Number(sceneWeekday) || 0) % 7 + 7) % 7;
    const day = Math.max(1, Number(storyDay) || 1);
    return ((dow - (day - 1)) % 7 + 7) % 7;
}

/** Deploy / prefs → `/api/init` atmosphere fields. Weekday is this scene's name. */
export function atmosphereFieldsFromDeploy({
    startStoryDay = 1,
    startWeekday = 0,
    startClockMinutes = 9 * 60,
    weather = '',
    temp = '',
} = {}) {
    const day = Math.max(1, parseInt(String(startStoryDay), 10) || 1);
    const sceneDow = ((parseInt(String(startWeekday), 10) || 0) % 7 + 7) % 7;
    const rawMins = Number(startClockMinutes);
    const mins = Number.isFinite(rawMins) ? clampChronoMinutes(rawMins) : 9 * 60;
    const out = {
        start_day: day,
        start_clock_minutes: mins,
        start_weekday: startWeekdayAnchor(sceneDow, day),
    };
    const w = String(weather || '').trim();
    const t = String(temp || '').trim();
    if (w) out.weather = w;
    if (t) out.temp = t;
    return out;
}

/** Minutes since midnight from HTML `type="time"` value (`HH:MM` or `HH:MM:SS`). */
export function clockMinutesFromTimeInput(value) {
    const raw = String(value || '').trim();
    if (!raw) return null;
    const parts = raw.split(':').map((p) => parseInt(p, 10));
    if (parts.length < 2 || parts.some((n) => !Number.isFinite(n))) return null;
    const h = parts[0];
    const m = parts[1];
    if (h < 0 || h > 23 || m < 0 || m > 59) return null;
    return clampChronoMinutes(h * 60 + m);
}

export function timeInputFromClockMinutes(minutes) {
    const m = clampChronoMinutes(minutes);
    const h = Math.floor(m / 60);
    const min = m % 60;
    return `${String(h).padStart(2, '0')}:${String(min).padStart(2, '0')}`;
}
