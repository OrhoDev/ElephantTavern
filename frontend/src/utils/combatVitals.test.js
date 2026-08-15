import { describe, expect, it } from 'vitest';
import {
    resourceIsDepleted,
    shouldDimResourceMeter,
    shouldShowCombatVitals,
} from './combatVitals';

describe('combatVitals', () => {
    it('detects combat from dpr flags', () => {
        expect(shouldShowCombatVitals({ dpr: { combat_active: true } })).toBe(true);
        expect(shouldShowCombatVitals({ dpr: { is_combat_move: true } })).toBe(true);
        expect(shouldShowCombatVitals({ dpr: { mode: 'combat' } })).toBe(true);
        expect(shouldShowCombatVitals({ dpr: { combat_active: false } })).toBe(false);
    });

    it('detects a single depleted resource', () => {
        expect(resourceIsDepleted(80, 100)).toBe(true);
        expect(resourceIsDepleted(100, 100)).toBe(false);
        expect(resourceIsDepleted(50, 50)).toBe(false);
    });

    it('dims only a full meter when out of combat', () => {
        expect(
            shouldDimResourceMeter({
                diagnostics: { dpr: { combat_active: false } },
                current: 100,
                max: 100,
            }),
        ).toBe(true);
        expect(
            shouldDimResourceMeter({
                diagnostics: { dpr: { combat_active: false } },
                current: 85,
                max: 100,
            }),
        ).toBe(false);
        expect(
            shouldDimResourceMeter({
                diagnostics: { dpr: { combat_active: true } },
                current: 100,
                max: 100,
            }),
        ).toBe(false);
        expect(
            shouldDimResourceMeter({
                diagnostics: null,
                current: 100,
                max: 100,
                forceBright: true,
            }),
        ).toBe(false);
    });
});
