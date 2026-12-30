import { describe, expect, it } from 'vitest';
import { promptGauge, shortCount } from './promptGauge';

describe('promptGauge', () => {
    it('counts the instructions too and splits the rest', () => {
        const gauge = promptGauge({
            cap_chars: 30000, final_chars: 15000, estimated_tokens: 3750, system_chars: 10000, system_estimated_tokens: 2500,
            shares: { story: 9000, memory: 3000, world: 2000, turn: 1000 }, truncated: false,
        });
        expect(gauge.percent).toBe(63);
        expect(gauge.tokens).toBe(6250);
        expect(gauge.room).toBe(10000);
        expect(gauge.parts.map((p) => [p.key, p.percent])).toEqual([['system', 40], ['story', 36], ['memory', 12], ['world', 8], ['turn', 4]]);
        expect(shortCount(6250)).toBe('6.3k');
    });

    it('stays away when there was no prompt', () => {
        expect(promptGauge(undefined)).toBeNull();
        expect(promptGauge({ cap_chars: 0, final_chars: 5 })).toBeNull();
    });
});
