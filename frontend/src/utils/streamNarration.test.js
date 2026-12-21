import { describe, expect, it } from 'vitest';
import { extractStreamingNarration, stripStreamingLedger } from './streamNarration';

describe('stripStreamingLedger', () => {
    it('cuts a finished and a still-arriving ledger block', () => {
        expect(stripStreamingLedger('She nods.\n<ledger>\nnone\n</ledger>').trim()).toBe('She nods.');
        expect(stripStreamingLedger('She nods.\n<ledger>\nitem Ren "comp').trim()).toBe('She nods.');
        expect(stripStreamingLedger('She nods.\n<ledg').trim()).toBe('She nods.');
        expect(stripStreamingLedger('She nods.\n<').trim()).toBe('She nods.');
    });

    it('leaves prose and speaker tags alone', () => {
        const spoken = '<Mira>Keep the ledger shut.</Mira>';
        expect(stripStreamingLedger(spoken)).toBe(spoken);
        expect(extractStreamingNarration('<narration>Rain.<ledger>')).toBe('Rain.');
    });
});
