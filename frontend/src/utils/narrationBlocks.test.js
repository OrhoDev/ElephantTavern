import { describe, expect, it } from 'vitest';
import {
    narrationNeedsClientParse,
    parseTaggedProseToPlayBlocks,
    parsedNarrationToPlayBlocks,
    streamingNarrationToPlayBlocks,
} from './narrationBlocks';

const characters = [{ name: 'Ren Carver' }, { name: 'Jordan Reed', is_player: true }];

describe('tagged prose play blocks', () => {
    it('detects live wire tags', () => {
        expect(narrationNeedsClientParse('<Ren Carver>Hi.</>')).toBe(true);
        expect(narrationNeedsClientParse('Just prose.')).toBe(false);
    });

    it('splits bare closes into Ren dialogue strips', () => {
        const raw =
            "Ren watched the sign.\n" +
            "<Ren Carver>Park around back.</>\n" +
            "She pulled her mitts off.\n" +
            "<Ren Carver>And listen. You're just some guy.&</>";
        const blocks = parseTaggedProseToPlayBlocks(raw, {
            characters,
            userCharacterName: 'Jordan Reed',
        });
        expect(blocks.map((b) => b.kind)).toEqual([
            'narration',
            'dialogue',
            'narration',
            'dialogue',
        ]);
        expect(blocks[1]).toMatchObject({ speaker: 'Ren Carver', text: 'Park around back.' });
        expect(blocks[3].text).toContain("You're just some guy.");
        expect(blocks.every((b) => !String(b.text).includes('<Ren Carver>'))).toBe(true);
        expect(blocks.every((b) => !String(b.text).includes('</>'))).toBe(true);
    });

    it('is used by parsedNarrationToPlayBlocks', () => {
        const out = parsedNarrationToPlayBlocks(
            'Rain on the glass. <Ren Carver>Anyway.</> She nodded.',
            { characters, userCharacterName: 'Jordan Reed' },
        );
        expect(out.some((b) => b.kind === 'dialogue' && b.speaker === 'Ren Carver')).toBe(true);
    });

    it('formats closed tags while streaming without waiting for panels', () => {
        const partial =
            'The truck rolled up.\n' +
            '<Ren Carver>Park down the block.</>\n' +
            '<Ren Carver>And hey.';
        const blocks = streamingNarrationToPlayBlocks(partial, {
            characters,
            userCharacterName: 'Jordan Reed',
        });
        expect(blocks.some((b) => b.kind === 'dialogue' && b.speaker === 'Ren Carver')).toBe(true);
        expect(blocks.every((b) => !String(b.text).includes('<Ren Carver>Park'))).toBe(true);
        // Incomplete trailing open stays as narration (no flicker into a false strip).
        const trailing = blocks[blocks.length - 1];
        expect(trailing.kind).toBe('narration');
        expect(trailing.text).toContain('<Ren Carver>And hey.');
    });

    it('falls back to plain narration when no closed tags yet', () => {
        const blocks = streamingNarrationToPlayBlocks('Snow on the curb.', {
            characters,
            userCharacterName: 'Jordan Reed',
        });
        expect(blocks).toEqual([{ kind: 'narration', text: 'Snow on the curb.' }]);
    });

    it.each([['Мира Ашфорд', 'Осторожно, ступенька.'], ['綾', '足元に気をつけて。']])('shows who speaks when the name is %s', (name, line) => {
        const blocks = parseTaggedProseToPlayBlocks(`…\n<${name}>${line}</>`, { characters: [{ name }] });
        expect(blocks).toContainEqual({ kind: 'dialogue', speaker: name, text: line, framed: true });
    });
});
