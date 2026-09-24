/** Time-of-day bands. Must match `get_fuzzy_time_string` in engine/context/prompt_blocks.py. */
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

export function clampChronoMinutes(minutes) {
    const n = Number(minutes);
    if (!Number.isFinite(n)) return 0;
    const wrapped = ((Math.trunc(n) % DAY_MINUTES) + DAY_MINUTES) % DAY_MINUTES;
    return Math.max(0, Math.min(DAY_MINUTES - 1, wrapped));
}

export function chronoBandFromMinutes(minutes) {
    const m = clampChronoMinutes(minutes);
    if (m < 300) return 'Late Night';
    if (m < 720) return 'Morning';
    if (m < 1020) return 'Afternoon';
    if (m < 1200) return 'Evening';
    return 'Night';
}

export function chronoWeekdayIndex(day, startWeekday = 0) {
    const d = Math.max(1, Number(day) || 1);
    const start = ((Number(startWeekday) || 0) % 7 + 7) % 7;
    return (start + d - 1) % 7;
}

export function chronoWeekdayLabel(day, startWeekday = 0) {
    return CHRONO_DOW_FULL[chronoWeekdayIndex(day, startWeekday)];
}
