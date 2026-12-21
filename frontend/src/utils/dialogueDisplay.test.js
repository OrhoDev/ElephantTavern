import { describe, expect, it } from 'vitest';
import {
    annotateDialogueHeaders,
    expandMixedNarrationBlocks,
    isEchoedPlayerDialogue,
    resolveSpeakerKey,
    shouldExpandMixedNarrationBlocks,
    stripLeadingSpeakerPrefix,
    stripOuterDialogueQuotes,
    stripTrailingEchoedUserQuote,
} from './dialogueDisplay';

const roster = [
    { name: 'Guild Officer Kesh' },
    { name: 'Mira Ashford' },
];

describe('resolveSpeakerKey', () => {
    it('normalizes short names to roster entries', () => {
        expect(resolveSpeakerKey('Kesh', roster)).toBe('guild officer kesh');
        expect(resolveSpeakerKey('Guild Officer Kesh', roster)).toBe('guild officer kesh');
        expect(resolveSpeakerKey('Ren', [{ name: 'Ren Carver' }])).toBe('ren carver');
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

    it('hides all dialogue headers in a 1:1 character-DM scene', () => {
        const oneToOne = [{ name: 'Ren Carver' }];
        const blocks = [
            { kind: 'dialogue', speaker: 'Ren Carver', text: 'Coffee line.' },
            { kind: 'narration', text: 'She taps her tally sticks.' },
            { kind: 'dialogue', speaker: 'Ren Carver', text: 'Hotdog line.' },
        ];
        const out = annotateDialogueHeaders(blocks, oneToOne, { soleNpcName: 'Ren Carver' });
        expect(out[0].hideDialogueHeader).toBe(true);
        expect(out[2].hideDialogueHeader).toBe(true);
    });
});

describe('shouldExpandMixedNarrationBlocks', () => {
    it('skips re-parse when server sent panels', () => {
        expect(shouldExpandMixedNarrationBlocks({ panels: [{ type: 'narration', text: 'x' }] })).toBe(false);
        expect(shouldExpandMixedNarrationBlocks({ narration_text: 'x' })).toBe(true);
        expect(shouldExpandMixedNarrationBlocks({ panels: [] })).toBe(true);
    });
});

describe('expandMixedNarrationBlocks', () => {
    it('splits narration that still embeds speaker-prefixed dialogue', () => {
        const blocks = [
            { kind: 'narration', text: 'She taps her sticks. Ren: "Coffee line."' },
        ];
        const out = expandMixedNarrationBlocks(blocks, {
            characters: [{ name: 'Ren Carver' }],
            userCharacterName: 'You',
        });
        expect(out.some((b) => b.kind === 'dialogue' && /Coffee line/.test(b.text))).toBe(true);
        expect(out.some((b) => b.kind === 'narration' && /taps her sticks/.test(b.text))).toBe(true);
    });
});

describe('stripLeadingSpeakerPrefix', () => {
    it('removes a redundant speaker prefix from dialogue text', () => {
        const roster = [{ name: 'Ren Carver' }];
        expect(stripLeadingSpeakerPrefix('Ren: "Hello."', 'Ren Carver', roster)).toBe('"Hello."');
        expect(stripLeadingSpeakerPrefix('Ren Carver: Hello.', 'Ren Carver', roster)).toBe('Hello.');
    });
});

describe('stripOuterDialogueQuotes', () => {
    it('removes one outer quote layer so framing does not stack', () => {
        expect(stripOuterDialogueQuotes('"Fair enough, man."')).toBe('Fair enough, man.');
        expect(stripOuterDialogueQuotes('“Fair enough, man.”')).toBe('Fair enough, man.');
        expect(stripOuterDialogueQuotes('Fair enough, man.')).toBe('Fair enough, man.');
    });
});

describe('player dialogue echo filters', () => {
    it('detects player-attributed dialogue panels', () => {
        expect(
            isEchoedPlayerDialogue('Ren?', '"Ren?"', {
                speaker: 'Mira Ashford',
                userCharacterName: 'Mira Ashford',
                characters: [{ name: 'Mira Ashford' }, { name: 'Ren Carver' }],
            }),
        ).toBe(true);
    });

    it('detects a quoted line buried in stage directions', () => {
        const userInput = [
            '*I raise an eyebrow, lowering my voice so only Ren hears.*',
            '"Really? Does he do that?"',
            '*I ask, intrigued.*',
        ].join('\n');
        expect(isEchoedPlayerDialogue('Really? Does he do that?', userInput, {
            speaker: 'Ren Carver',
            userCharacterName: 'Jordan Reed',
            characters: [{ name: 'Jordan Reed' }, { name: 'Ren Carver' }, { name: 'Mira Ashford' }],
        })).toBe(true);
        expect(isEchoedPlayerDialogue('Yeah, he does that sometimes, man.', userInput, {
            speaker: 'Mira Ashford',
        })).toBe(false);
    });

    it('detects anonymous panels that match the user line', () => {
        expect(isEchoedPlayerDialogue('Ren?', '"Ren?"', {})).toBe(true);
        expect(isEchoedPlayerDialogue('Ren?', 'Ren?', {})).toBe(true);
        expect(isEchoedPlayerDialogue('Not that', '"Ren?"', {})).toBe(false);
    });

    it('strips a trailing echoed quote from narration prose', () => {
        const prose =
            'She keeps her gaze on the floorboards.\n"Ren?"';
        expect(stripTrailingEchoedUserQuote(prose, '"Ren?"')).toBe(
            'She keeps her gaze on the floorboards.',
        );
        expect(stripTrailingEchoedUserQuote(prose, '"Hello?"')).toBe(prose);
    });
});
