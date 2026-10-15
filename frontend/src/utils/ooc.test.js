import { describe, expect, it } from 'vitest';
import { splitPlayerOoc, stripOocFromDisplayBlocks } from './ooc';

describe('splitPlayerOoc', () => {
    it('extracts paren OOC and keeps IC text', () => {
        expect(splitPlayerOoc('*I wait.* (OOC: Keep Ramona quiet)')).toEqual({
            ic: '*I wait.*',
            ooc: 'Keep Ramona quiet',
        });
    });
});

describe('stripOocFromDisplayBlocks', () => {
    it('moves narrator (OOC: …) into a separate note and strips it from prose', () => {
        const { blocks, ooc } = stripOocFromDisplayBlocks([
            {
                kind: 'narration',
                text: '(OOC: Hello — directive received. Feature works. ) Kim stops mid-roll.',
            },
            { kind: 'dialogue', speaker: 'Kim Pine', text: 'Sure.' },
        ]);
        expect(ooc).toBe('Hello — directive received. Feature works.');
        expect(blocks).toEqual([
            { kind: 'narration', text: 'Kim stops mid-roll.' },
            { kind: 'dialogue', speaker: 'Kim Pine', text: 'Sure.' },
        ]);
    });

    it('supports [[ooc: …]] and drops OOC-only blocks', () => {
        const { blocks, ooc } = stripOocFromDisplayBlocks([
            { kind: 'narration', text: '[[ooc: ack]]' },
        ]);
        expect(ooc).toBe('ack');
        expect(blocks).toEqual([]);
    });

    it('leaves blocks without OOC markers unchanged', () => {
        const src = [{ kind: 'narration', text: 'The cafe hums.' }];
        expect(stripOocFromDisplayBlocks(src)).toEqual({ blocks: src, ooc: '' });
    });
});
