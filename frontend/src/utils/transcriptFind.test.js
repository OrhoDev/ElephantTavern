import { describe, expect, it } from 'vitest';
import { findTranscriptHits } from './transcriptFind';

describe('findTranscriptHits', () => {
    const turns = [
        {
            user_input: 'The radiator is loud.',
            panels: [{ type: 'narration', text: 'Ren stays on the couch.' }],
        },
        {
            user_input: 'Later.',
            panels: [{ type: 'dialogue', speaker: 'Ren Carver', text: 'The radiator again.' }],
        },
    ];

    it('walks hits in reading order and wraps across turns', () => {
        const hits = findTranscriptHits(turns, 'radiator');
        expect(hits.map((hit) => hit.idx)).toEqual([0, 1]);
        expect(hits[0].part.startsWith('user:')).toBe(true);
        expect(hits[1].part).toBe('block:0');
        expect(hits[1].start).toBe(4);
    });

    it('returns nothing for a blank query', () => {
        expect(findTranscriptHits(turns, '  ')).toEqual([]);
    });
});
