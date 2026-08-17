import { describe, expect, it } from 'vitest';
import { buildPlayTurnRailChips, railChipLabel } from './PlayTurnStatus';

describe('railChipLabel', () => {
    it('maps occupancy arrival, same site, combat, and off', () => {
        expect(railChipLabel({ id: 'occupancy', reason: 'arrived', detail: 'Kim Pine' })).toBe(
            'Arrived: Kim Pine',
        );
        expect(railChipLabel({ id: 'occupancy', reason: 'same_site' })).toBe('Same site');
        expect(railChipLabel({ id: 'occupancy', reason: 'combat' })).toBe('Combat');
        expect(railChipLabel({ id: 'occupancy', reason: 'off' })).toBe('Off');
    });

    it('maps referee social skip vs ran vs blocked', () => {
        expect(railChipLabel({ id: 'referee', reason: 'social', ran: false })).toBe('Skipped · social');
        expect(railChipLabel({ id: 'referee', reason: 'ran', ran: true })).toBe('Ran');
        expect(railChipLabel({ id: 'referee', reason: 'blocked', ran: false })).toBe('Blocked');
    });

    it('maps analyst identities', () => {
        expect(railChipLabel({ id: 'analyst', reason: 'deferred' })).toBe('Queued');
        expect(railChipLabel({ id: 'analyst', reason: 'world', ran: true })).toBe('World graph');
        expect(railChipLabel({ id: 'analyst', reason: 'sandbox', ran: true })).toBe('Sandbox');
        expect(railChipLabel({ id: 'analyst', reason: 'skipped' })).toBe('Skipped');
    });
});

describe('buildPlayTurnRailChips', () => {
    it('preserves occupancy → referee → intent → narration → analyst order', () => {
        const chips = buildPlayTurnRailChips({
            turn_rail: [
                { id: 'occupancy', ran: false, reason: 'same_site' },
                { id: 'referee', ran: false, reason: 'social' },
                { id: 'intent', ran: false, reason: 'skipped' },
                { id: 'narration', ran: true, reason: 'ran' },
                { id: 'analyst', ran: false, reason: 'deferred' },
            ],
        });
        expect(chips.map((c) => c.id)).toEqual([
            'occupancy',
            'referee',
            'intent',
            'narration',
            'analyst',
        ]);
        expect(chips.map((c) => c.label)).toEqual([
            'Same site',
            'Skipped · social',
            'Skipped',
            'Ran',
            'Queued',
        ]);
    });
});
