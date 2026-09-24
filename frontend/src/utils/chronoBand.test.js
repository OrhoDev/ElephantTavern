import { describe, expect, it } from 'vitest';
import {
    chronoBandFromMinutes,
    chronoWeekdayIndex,
    chronoWeekdayLabel,
    clampChronoMinutes,
} from './chronoBand';

describe('chronoBandFromMinutes', () => {
    it('matches the engine fuzzy clock bands', () => {
        expect(chronoBandFromMinutes(0)).toBe('Late Night');
        expect(chronoBandFromMinutes(299)).toBe('Late Night');
        expect(chronoBandFromMinutes(300)).toBe('Morning');
        expect(chronoBandFromMinutes(719)).toBe('Morning');
        expect(chronoBandFromMinutes(720)).toBe('Afternoon');
        expect(chronoBandFromMinutes(1019)).toBe('Afternoon');
        expect(chronoBandFromMinutes(1020)).toBe('Evening');
        expect(chronoBandFromMinutes(1199)).toBe('Evening');
        expect(chronoBandFromMinutes(1200)).toBe('Night');
        expect(chronoBandFromMinutes(1439)).toBe('Night');
    });

    it('does not invent an hour', () => {
        expect(chronoBandFromMinutes(19 * 60)).toBe('Evening');
        expect(chronoBandFromMinutes(19 * 60)).not.toMatch(/\d/);
    });
});

describe('chronoWeekdayLabel', () => {
    it('uses Sunday as weekday 0, day 1', () => {
        expect(chronoWeekdayIndex(1, 0)).toBe(0);
        expect(chronoWeekdayLabel(1, 0)).toBe('Sunday');
        expect(chronoWeekdayLabel(2, 0)).toBe('Monday');
        expect(chronoWeekdayLabel(5, 0)).toBe('Thursday');
        expect(chronoWeekdayIndex(5, 0)).toBe(4);
    });
});

describe('clampChronoMinutes', () => {
    it('wraps past midnight', () => {
        expect(clampChronoMinutes(24 * 60)).toBe(0);
        expect(clampChronoMinutes(-1)).toBe(1439);
    });
});
