import { describe, expect, it } from 'vitest';
import { pickTalkStarters } from './talkStarters';

describe('pickTalkStarters', () => {
    it('offers the shipped cast when that is the whole library', () => {
        const rows = pickTalkStarters({
            worlds: [{ id: 'ashfall_crossing', display_name: 'Ashfall Crossing' }],
            personas: [
                { world_id: 'ashfall_crossing', char_key: 'ren_carver', name: 'Ren Carver', type: 'character' },
                { world_id: 'ashfall_crossing', char_key: 'jordan_reed', name: 'Jordan Reed', type: 'character' },
                { world_id: 'ashfall_crossing', char_key: 'you', name: 'You', type: 'persona' },
            ],
        });
        expect(rows.map((p) => p.name)).toEqual(['Jordan Reed', 'Ren Carver']);
        expect(rows[0].world_label).toBe('Ashfall Crossing');
    });

    it('prefers your own characters over the shipped cast', () => {
        const rows = pickTalkStarters({
            worlds: [
                { id: 'ashfall_crossing', display_name: 'Ashfall Crossing' },
                { id: 'standalone', display_name: 'Standalone' },
            ],
            personas: [
                { world_id: 'ashfall_crossing', char_key: 'ren_carver', name: 'Ren Carver', type: 'character' },
                { world_id: 'standalone', char_key: 'nyx', name: 'Nyx', type: 'character' },
            ],
        });
        expect(rows.map((p) => p.char_key)).toEqual(['nyx', 'ren_carver']);
    });
});