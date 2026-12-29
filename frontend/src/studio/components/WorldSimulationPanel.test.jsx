import { describe, expect, it } from 'vitest';
import { configPatchFromSimulation, simulationFromConfig } from './WorldSimulationPanel';

const saved = (tiers) => configPatchFromSimulation(simulationFromConfig({ system_math: { damage_tiers: tiers } }))
    .system_math.damage_tiers;

describe('damage ranges', () => {
    it('keeps what the world has and fills in the rest', () => {
        expect(saved({ medium: [10, 18], minor: 5 })).toEqual({ minor: [5, 5], medium: [10, 18], major: [25, 40] });
        expect(saved(undefined)).toEqual({ minor: [3, 8], medium: [12, 20], major: [25, 40] });
    });

    it('saves typed values as ordered numbers', () => {
        const sim = simulationFromConfig({});
        sim.damageRanges = { ...sim.damageRanges, medium: ['20', '12'], major: ['', '50'] };
        expect(configPatchFromSimulation(sim).system_math.damage_tiers)
            .toEqual({ minor: [3, 8], medium: [12, 20], major: [25, 50] });
    });
});
