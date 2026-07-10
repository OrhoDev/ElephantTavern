import { describe, expect, it } from 'vitest';
import { parseNarration } from './parser';
import { narrationNeedsClientParse, parsedNarrationToPlayBlocks } from './narrationBlocks';

describe('narrationNeedsClientParse', () => {
    it('skips plain prose', () => {
        expect(narrationNeedsClientParse('Jordan dives low. Kesh steps forward.')).toBe(false);
    });

    it('detects quoted dialogue', () => {
        expect(narrationNeedsClientParse('Kesh shouts, "Sector four!"')).toBe(true);
    });
});

describe('parsedNarrationToPlayBlocks', () => {
    it('returns a single narration block for plain prose', () => {
        const blocks = parsedNarrationToPlayBlocks('The rain falls on the plaza.');
        expect(blocks).toEqual([{ kind: 'narration', text: 'The rain falls on the plaza.' }]);
    });
});

describe('parseNarration', () => {
    it('splits mixed prose into narration and dialogue with speaker attribution', () => {
        const raw =
            'Jordan dives low. Kesh shouts, "Sector four, more sashes!" Ren yelps.';
        const panels = parseNarration(raw, {
            characters: [{ name: 'Kesh' }, { name: 'Jordan Reed' }],
        });
        const dialogue = panels.filter((p) => p.type === 'dialogue');
        expect(dialogue.length).toBe(1);
        expect(dialogue[0].text).toBe('Sector four, more sashes!');
        expect(dialogue[0].speaker).toBe('Kesh');
        expect(panels.some((p) => p.type === 'explanation')).toBe(true);
    });

    it('does not attribute NPC dialogue to the player character', () => {
        const raw =
            'A gray-sashed officer eyes Jordan Reed with suspicion. "Can I help you, traveler?" they ask.';
        const panels = parseNarration(raw, {
            characters: [{ name: 'Jordan Reed' }],
            userCharacterName: 'Jordan Reed',
        });
        const dialogue = panels.filter((p) => p.type === 'dialogue');
        expect(dialogue.length).toBe(1);
        expect(dialogue[0].speaker).toBeFalsy();
    });
});
