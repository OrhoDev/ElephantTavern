import { describe, expect, it } from 'vitest';
import {
    combatActiveFromDiagnostics,
    diagnosticsForCombatChrome,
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

    it('treats a vitals hit as meters, not as combat', () => {
        const diag = {
            dpr: { is_combat_move: true, combat_active: false },
            analyst_pipeline: { extractions: [{ type: 'vitals_delta' }] },
        };
        expect(shouldShowCombatVitals(diag)).toBe(true);
        expect(combatActiveFromDiagnostics(diag)).toBe(false);
        expect(combatActiveFromDiagnostics({
            analyst_pipeline: { extractions: [{ type: 'combat_state', combat_active: true }] },
        })).toBe(true);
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

    it('follows the active draft, not a stale last response', () => {
        const peaceful = { dpr: { combat_active: false } };
        const combat = { dpr: { combat_active: true } };
        const turns = [
            {
                active_draft_index: 1,
                diagnostics: combat,
                drafts: [
                    { diagnostics: combat },
                    { diagnostics: peaceful },
                ],
            },
        ];
        const diag = diagnosticsForCombatChrome(turns, combat, 0);
        expect(diag).toBe(peaceful);
        expect(shouldShowCombatVitals(diag)).toBe(false);
    });

    it('does not borrow lastDiagnostics for an older beat with no diagnostics', () => {
        const combat = { dpr: { combat_active: true } };
        const turns = [
            {
                active_draft_index: 0,
                diagnostics: combat,
                drafts: [{ narration_text: 'quiet street' }],
            },
            {
                active_draft_index: 0,
                drafts: [{ diagnostics: { dpr: { combat_active: false } } }],
            },
        ];
        expect(diagnosticsForCombatChrome(turns, combat, 0)).toBeNull();
        expect(shouldShowCombatVitals(diagnosticsForCombatChrome(turns, combat, 0))).toBe(false);
    });

    it('falls back to lastDiagnostics only for the live latest turn', () => {
        const combat = { dpr: { combat_active: true } };
        const turns = [{ _pending: true, narration_text: '' }];
        expect(diagnosticsForCombatChrome(turns, combat, 0)).toBe(combat);
        expect(diagnosticsForCombatChrome(turns, combat, null)).toBe(combat);
        expect(diagnosticsForCombatChrome([], combat, null)).toBeNull();
    });
});
