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

export function chronoWeekdayIndex(day, startWeekday = 0) {
    const d = Math.max(1, Number(day) || 1);
    const start = ((Number(startWeekday) || 0) % 7 + 7) % 7;
    return (start + d - 1) % 7;
}

export function chronoWeekdayLabel(day, startWeekday = 0) {
    return CHRONO_DOW_FULL[chronoWeekdayIndex(day, startWeekday)];
}
