import { describe, expect, it } from 'vitest';
import {
    narrationNeedsClientParse,
    parseTaggedProseToPlayBlocks,
    parsedNarrationToPlayBlocks,
    streamingNarrationToPlayBlocks,
} from './narrationBlocks';

const characters = [{ name: 'Kim Pine' }, { name: 'Jack Doyle', is_player: true }];

describe('tagged prose play blocks', () => {
    it('detects live wire tags', () => {
        expect(narrationNeedsClientParse('<Kim Pine>Hi.</>')).toBe(true);
        expect(narrationNeedsClientParse('Just prose.')).toBe(false);
    });

    it('splits bare closes into Kim dialogue strips', () => {
        const raw =
            "Kim watched the sign.\n" +
            "<Kim Pine>Park around back.</>\n" +
            "She pulled her mitts off.\n" +
            "<Kim Pine>And listen. You're just some guy.&</>";
        const blocks = parseTaggedProseToPlayBlocks(raw, {
            characters,
            userCharacterName: 'Jack Doyle',
        });
        expect(blocks.map((b) => b.kind)).toEqual([
            'narration',
            'dialogue',
            'narration',
            'dialogue',
        ]);
        expect(blocks[1]).toMatchObject({ speaker: 'Kim Pine', text: 'Park around back.' });
        expect(blocks[3].text).toContain("You're just some guy.");
        expect(blocks.every((b) => !String(b.text).includes('<Kim Pine>'))).toBe(true);
        expect(blocks.every((b) => !String(b.text).includes('</>'))).toBe(true);
    });

    it('is used by parsedNarrationToPlayBlocks', () => {
        const out = parsedNarrationToPlayBlocks(
            'Rain on the glass. <Kim Pine>Anyway.</> She nodded.',
            { characters, userCharacterName: 'Jack Doyle' },
        );
        expect(out.some((b) => b.kind === 'dialogue' && b.speaker === 'Kim Pine')).toBe(true);
    });

    it('formats closed tags while streaming without waiting for panels', () => {
        const partial =
            'The truck rolled up.\n' +
            '<Kim Pine>Park down the block.</>\n' +
            '<Kim Pine>And hey.';
        const blocks = streamingNarrationToPlayBlocks(partial, {
            characters,
            userCharacterName: 'Jack Doyle',
        });
        expect(blocks.some((b) => b.kind === 'dialogue' && b.speaker === 'Kim Pine')).toBe(true);
        expect(blocks.every((b) => !String(b.text).includes('<Kim Pine>Park'))).toBe(true);
        // Incomplete trailing open stays as narration (no flicker into a false strip).
        const trailing = blocks[blocks.length - 1];
        expect(trailing.kind).toBe('narration');
        expect(trailing.text).toContain('<Kim Pine>And hey.');
    });

    it('falls back to plain narration when no closed tags yet', () => {
        const blocks = streamingNarrationToPlayBlocks('Snow on the curb.', {
            characters,
            userCharacterName: 'Jack Doyle',
        });
        expect(blocks).toEqual([{ kind: 'narration', text: 'Snow on the curb.' }]);
    });
});
