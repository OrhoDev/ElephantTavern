import { describe, expect, it } from 'vitest';
import {
    CHRONO_BANDS,
    chronoBandFromMinutes,
    chronoWeekdayIndex,
    chronoWeekdayLabel,
    minutesForChronoBand,
    startWeekdayAnchor,
    atmosphereFieldsFromDeploy,
    clockMinutesFromTimeInput,
    timeInputFromClockMinutes,
} from './chronoBand';

describe('chronoBandFromMinutes', () => {
    it('maps canonical band boundaries', () => {
        expect(chronoBandFromMinutes(0)).toBe('Late Night');
        expect(chronoBandFromMinutes(299)).toBe('Late Night');
        expect(chronoBandFromMinutes(300)).toBe('Dawn');
        expect(chronoBandFromMinutes(419)).toBe('Dawn');
        expect(chronoBandFromMinutes(420)).toBe('Morning');
        expect(chronoBandFromMinutes(659)).toBe('Morning');
        expect(chronoBandFromMinutes(660)).toBe('Midday');
        expect(chronoBandFromMinutes(839)).toBe('Midday');
        expect(chronoBandFromMinutes(840)).toBe('Afternoon');
        expect(chronoBandFromMinutes(1019)).toBe('Afternoon');
        expect(chronoBandFromMinutes(1020)).toBe('Dusk');
        expect(chronoBandFromMinutes(1079)).toBe('Dusk');
        expect(chronoBandFromMinutes(1080)).toBe('Evening');
        expect(chronoBandFromMinutes(1199)).toBe('Evening');
        expect(chronoBandFromMinutes(1200)).toBe('Night');
        expect(chronoBandFromMinutes(1439)).toBe('Night');
    });

    it('returns labels without digits for typical play times', () => {
        expect(chronoBandFromMinutes(19 * 60)).toBe('Evening');
        expect(chronoBandFromMinutes(19 * 60)).not.toMatch(/\d/);
    });
});

describe('clockMinutesFromTimeInput', () => {
    it('parses HH:MM and round-trips', () => {
        expect(clockMinutesFromTimeInput('09:00')).toBe(9 * 60);
        expect(clockMinutesFromTimeInput('19:30')).toBe(19 * 60 + 30);
        expect(timeInputFromClockMinutes(19 * 60 + 2)).toBe('19:02');
    });
});

describe('chronoWeekdayLabel', () => {
    it('indexes from start_weekday', () => {
        expect(chronoWeekdayIndex(1, 0)).toBe(0);
        expect(chronoWeekdayLabel(1, 0)).toBe('Sunday');
        expect(chronoWeekdayLabel(2, 0)).toBe('Monday');
        expect(chronoWeekdayLabel(5, 0)).toBe('Thursday');
        expect(chronoWeekdayIndex(5, 0)).toBe(4);
    });

    it('keeps the chosen scene weekday when story day is not 1', () => {
        const friday = 5;
        const day = 5;
        const anchor = startWeekdayAnchor(friday, day);
        expect(chronoWeekdayIndex(day, anchor)).toBe(friday);
        expect(chronoWeekdayLabel(day, anchor)).toBe('Friday');
        const fields = atmosphereFieldsFromDeploy({
            startStoryDay: day,
            startWeekday: friday,
            startClockMinutes: 19 * 60,
        });
        expect(fields.start_day).toBe(5);
        expect(fields.start_weekday).toBe(anchor);
        expect(chronoWeekdayLabel(fields.start_day, fields.start_weekday)).toBe('Friday');
    });
});

describe('minutesForChronoBand', () => {
    it('returns band starts for known labels', () => {
        expect(minutesForChronoBand('Morning')).toBe(420);
        expect(minutesForChronoBand('evening')).toBe(1080);
        expect(minutesForChronoBand('nope')).toBeNull();
        expect(CHRONO_BANDS.length).toBe(8);
    });
});
