import { describe, expect, it } from 'vitest';
import { annotateDialogueHeaders, resolveSpeakerKey } from './dialogueDisplay';

const roster = [
    { name: 'Guild Officer Kesh' },
    { name: 'Mira Ashford' },
];

describe('resolveSpeakerKey', () => {
    it('normalizes short names to roster entries', () => {
        expect(resolveSpeakerKey('Kesh', roster)).toBe('guild officer kesh');
        expect(resolveSpeakerKey('Guild Officer Kesh', roster)).toBe('guild officer kesh');
    });
});

describe('annotateDialogueHeaders', () => {
    it('hides repeat headers for the same speaker with narration between', () => {
        const blocks = [
            { kind: 'dialogue', speaker: 'Mira Ashford', text: 'First line.' },
            { kind: 'narration', text: 'she says, her voice a dry whisper.' },
            { kind: 'dialogue', speaker: 'Mira Ashford', text: 'Second line.' },
        ];
        const out = annotateDialogueHeaders(blocks, roster);
        expect(out[0].hideDialogueHeader).toBeFalsy();
        expect(out[2].hideDialogueHeader).toBe(true);
        expect(out[1].kind).toBe('narration');
    });

    it('treats Kesh and Guild Officer Kesh as one speaker', () => {
        const blocks = [
            { kind: 'dialogue', speaker: 'Guild Officer Kesh', text: 'Halt.' },
            { kind: 'narration', text: 'Kesh steps forward.' },
            { kind: 'dialogue', speaker: 'Kesh', text: 'Move along.' },
        ];
        const out = annotateDialogueHeaders(blocks, roster);
        expect(out[0].hideDialogueHeader).toBeFalsy();
        expect(out[2].hideDialogueHeader).toBe(true);
    });
});
