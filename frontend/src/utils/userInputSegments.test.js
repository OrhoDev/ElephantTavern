import { describe, expect, it } from 'vitest';
import {
    parseUserInputSegments,
    stripUserThoughtQuotes,
    userBodyForPlay,
    needsSpaceBetweenSegments,
} from './userInputSegments';

const THOUGHT_MARKERS = { narration: '', action: '*', dialogue: '"', thought: "'" };

describe('userBodyForPlay', () => {
    it('strips character name prefix', () => {
        expect(userBodyForPlay('Jordan Reed: "Hello"', 'Jordan Reed')).toBe('"Hello"');
    });
});

describe('stripUserThoughtQuotes', () => {
    it('strips outer quotes when punctuation trails the closing quote', () => {
        expect(
            stripUserThoughtQuotes(
                "'I manage to duck under and shove them aside, crashing into Ren's stall.'",
            ),
        ).toBe('I manage to duck under and shove them aside, crashing into Ren\'s stall.');
    });
});

describe('parseUserInputSegments (simple default)', () => {
    it('splits narration, prose, plain quotes, and dialogue', () => {
        const segs = parseUserInputSegments(
            "Jordan tenses. *I stumble back.* 'Don't pass out.' \"Hey—\"",
        );
        expect(segs).toEqual([
            { type: 'narration', text: 'Jordan tenses.' },
            { type: 'prose', text: 'I stumble back.' },
            { type: 'narration', text: " 'Don't pass out.'" },
            { type: 'dialogue', text: 'Hey—' },
        ]);
    });

    it('treats plain text as narration', () => {
        expect(parseUserInputSegments('Jordan scans the crowd.')).toEqual([
            { type: 'narration', text: 'Jordan scans the crowd.' },
        ]);
    });

    it('parses asterisk-quoted inner line as prose catch-all', () => {
        expect(parseUserInputSegments('*"He will not last."*')).toEqual([
            { type: 'prose', text: 'He will not last.' },
        ]);
    });

    it('splits prose spans and dialogue', () => {
        const segs = parseUserInputSegments(
            '*Retsu lunges.* *"Too slow."* "You swung at wind."',
        );
        expect(segs).toEqual([
            { type: 'prose', text: 'Retsu lunges.' },
            { type: 'prose', text: 'Too slow.' },
            { type: 'dialogue', text: 'You swung at wind.' },
        ]);
    });

    it('keeps monologue in asterisks as prose', () => {
        const segs = parseUserInputSegments('*Is that Ren standing up for me?*');
        expect(segs[0].type).toBe('prose');
    });

    it('parses double asterisks as prose emphasis', () => {
        expect(parseUserInputSegments('**I slam the door.**')).toEqual([
            { type: 'prose_emphasis', text: 'I slam the door.' },
        ]);
    });
});

describe('parseUserInputSegments (custom thought wrapper)', () => {
    it('splits dialogue, single-quoted thought, and dialogue', () => {
        const segs = parseUserInputSegments(
            '"Bastards!" \'I manage to duck under and shove them aside, crashing into Ren\'s stall.\' "Gah..."',
            THOUGHT_MARKERS,
        );
        expect(segs).toEqual([
            { type: 'dialogue', text: 'Bastards!' },
            {
                type: 'thought',
                text: 'I manage to duck under and shove them aside, crashing into Ren\'s stall.',
            },
            { type: 'dialogue', text: 'Gah...' },
        ]);
    });

    it('splits multiline thought, dialogue, and thought', () => {
        const segs = parseUserInputSegments(
            `'I take the hit directly to the head, my brain rattling inside my skull. I see stars for a moment, and I'm light on my feet.'
"Fucking hell...."
'I stammer out, my eyes blank.'`,
            THOUGHT_MARKERS,
        );
        expect(segs).toEqual([
            {
                type: 'thought',
                text:
                    'I take the hit directly to the head, my brain rattling inside my skull. I see stars for a moment, and I\'m light on my feet.',
            },
            { type: 'dialogue', text: 'Fucking hell....' },
            { type: 'thought', text: 'I stammer out, my eyes blank.' },
        ]);
    });

    it('keeps mid-sentence segments inline-friendly (narration/thought/narration)', () => {
        const segs = parseUserInputSegments(
            "Reed decides to keep yelling, 'I'm being loud', he tells himself.",
            THOUGHT_MARKERS,
        );
        expect(segs).toEqual([
            { type: 'narration', text: 'Reed decides to keep yelling,' },
            { type: 'thought', text: "I'm being loud" },
            { type: 'narration', text: ', he tells himself.' },
        ]);
    });

    it('preserves a space after a thought span before narration', () => {
        const segs = parseUserInputSegments("'I'll kill him' I thought.", THOUGHT_MARKERS);
        expect(segs).toEqual([
            { type: 'thought', text: "I'll kill him" },
            { type: 'narration', text: ' I thought.' },
        ]);
    });

    it('needsSpaceBetweenSegments when markup runs into the next word', () => {
        const segs = parseUserInputSegments("'I'll kill him'I thought.", THOUGHT_MARKERS);
        expect(segs).toEqual([
            { type: 'thought', text: "I'll kill him" },
            { type: 'narration', text: 'I thought.' },
        ]);
        expect(needsSpaceBetweenSegments(segs[0], segs[1])).toBe(true);
    });

    it('parses quotes inside asterisks as thought when thought wrapper is set', () => {
        expect(parseUserInputSegments('*"Too slow."*', THOUGHT_MARKERS)).toEqual([
            { type: 'thought', text: 'Too slow.' },
        ]);
    });

    it('parses a custom tilde action wrapper as prose', () => {
        const markers = { narration: '', action: '~', dialogue: '"', thought: "'" };
        expect(parseUserInputSegments('~I wave.~ "Hi."', markers)).toEqual([
            { type: 'prose', text: 'I wave.' },
            { type: 'dialogue', text: 'Hi.' },
        ]);
    });
});
