import { describe, expect, it } from 'vitest';
import { spokenSegments } from './spokenReply';

const blocks = [
    { kind: 'narration', text: 'The hall is quiet. (OOC: skip this)' },
    { kind: 'dialogue', speaker: 'Kim Pine', text: 'Not tonight.' },
    { kind: 'system', text: '[system] rule fired' },
];

const voices = {
    narratorVoice: 'Narr',
    characterVoice: 'Cast',
    characterVoices: { 'Kim Pine': 'KimVoice' },
};

describe('spokenSegments', () => {
    it('drops OOC, system rows, and speaker labels, and picks Kim’s voice', () => {
        const segments = spokenSegments(blocks, { spans: 'both', ...voices });
        expect(segments.map((row) => row.text)).toEqual([
            'The hall is quiet.',
            'Not tonight.',
        ]);
        expect(segments[0].voice).toBe('Narr');
        expect(segments[1].voice).toBe('KimVoice');
        expect(segments.some((row) => /kim pine/i.test(row.text))).toBe(false);
        expect(segments.some((row) => /ooc/i.test(row.text))).toBe(false);
    });

    it('speaks the words inside a labeled line', () => {
        const segments = spokenSegments(
            [{ kind: 'dialogue', speaker: 'Kim Pine', text: 'Kim Pine: "Not tonight."' }],
            { spans: 'speech', ...voices },
        );
        expect(segments.map((row) => row.text)).toEqual(['Not tonight.']);
        expect(segments[0].voice).toBe('KimVoice');
    });

    it('falls back to the shared character voice', () => {
        const segments = spokenSegments(blocks, {
            spans: 'both',
            narratorVoice: 'Narr',
            characterVoice: 'Cast',
        });
        expect(segments[1].voice).toBe('Cast');
    });

    it('honors the read setting', () => {
        expect(spokenSegments(blocks, { spans: 'speech', ...voices }).map((row) => row.kind))
            .toEqual(['dialogue']);
        expect(spokenSegments(blocks, { spans: 'narration', ...voices }).map((row) => row.kind))
            .toEqual(['narration']);
    });
});
