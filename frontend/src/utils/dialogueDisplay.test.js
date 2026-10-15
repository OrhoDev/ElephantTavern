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
        expect(resolveSpeakerKey('Kim', [{ name: 'Kim Pine' }])).toBe('kim pine');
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
        const oneToOne = [{ name: 'Kim Pine' }];
        const blocks = [
            { kind: 'dialogue', speaker: 'Kim Pine', text: 'Coffee line.' },
            { kind: 'narration', text: 'She taps her drumsticks.' },
            { kind: 'dialogue', speaker: 'Kim Pine', text: 'Hotdog line.' },
        ];
        const out = annotateDialogueHeaders(blocks, oneToOne, { soleNpcName: 'Kim Pine' });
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
            { kind: 'narration', text: 'She taps her sticks. Kim: "Coffee line."' },
        ];
        const out = expandMixedNarrationBlocks(blocks, {
            characters: [{ name: 'Kim Pine' }],
            userCharacterName: 'You',
        });
        expect(out.some((b) => b.kind === 'dialogue' && /Coffee line/.test(b.text))).toBe(true);
        expect(out.some((b) => b.kind === 'narration' && /taps her sticks/.test(b.text))).toBe(true);
    });
});

describe('stripLeadingSpeakerPrefix', () => {
    it('removes a redundant speaker prefix from dialogue text', () => {
        const roster = [{ name: 'Kim Pine' }];
        expect(stripLeadingSpeakerPrefix('Kim: "Hello."', 'Kim Pine', roster)).toBe('"Hello."');
        expect(stripLeadingSpeakerPrefix('Kim Pine: Hello.', 'Kim Pine', roster)).toBe('Hello.');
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
            isEchoedPlayerDialogue('Kim?', '"Kim?"', {
                speaker: 'Scott Pilgrim',
                userCharacterName: 'Scott Pilgrim',
                characters: [{ name: 'Scott Pilgrim' }, { name: 'Kim Pine' }],
            }),
        ).toBe(true);
    });

    it('detects a quoted line buried in stage directions', () => {
        const userInput = [
            '*I raise an eyebrow, lowering my voice so only Kim hears.*',
            '"Really? Does he do that?"',
            '*I ask, intrigued.*',
        ].join('\n');
        expect(isEchoedPlayerDialogue('Really? Does he do that?', userInput, {
            speaker: 'Kim Pine',
            userCharacterName: 'Jack Doyle',
            characters: [{ name: 'Jack Doyle' }, { name: 'Kim Pine' }, { name: 'Scott Pilgrim' }],
        })).toBe(true);
        expect(isEchoedPlayerDialogue('Yeah, he does that sometimes, man.', userInput, {
            speaker: 'Scott Pilgrim',
        })).toBe(false);
    });

    it('detects anonymous panels that match the user line', () => {
        expect(isEchoedPlayerDialogue('Kim?', '"Kim?"', {})).toBe(true);
        expect(isEchoedPlayerDialogue('Kim?', 'Kim?', {})).toBe(true);
        expect(isEchoedPlayerDialogue('Not that', '"Kim?"', {})).toBe(false);
    });

    it('strips a trailing echoed quote from narration prose', () => {
        const prose =
            'She keeps her gaze on the floorboards.\n"Kim?"';
        expect(stripTrailingEchoedUserQuote(prose, '"Kim?"')).toBe(
            'She keeps her gaze on the floorboards.',
        );
        expect(stripTrailingEchoedUserQuote(prose, '"Hello?"')).toBe(prose);
    });
});
