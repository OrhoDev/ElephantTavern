import { describe, expect, it } from 'vitest';
import { resolveAutoPairAction } from './autoPairMarkers';
import { DEFAULT_PROSE_MARKERS } from './proseMarkers';

describe('resolveAutoPairAction', () => {
    it('inserts dialogue quotes with the caret between them', () => {
        const next = resolveAutoPairAction({
            key: '"',
            value: 'Hello ',
            selectionStart: 6,
            selectionEnd: 6,
            markers: DEFAULT_PROSE_MARKERS,
        });
        expect(next).toEqual({
            value: 'Hello ""',
            selectionStart: 7,
            selectionEnd: 7,
        });
    });

    it('pairs action asterisks', () => {
        const next = resolveAutoPairAction({
            key: '*',
            value: '',
            selectionStart: 0,
            selectionEnd: 0,
            markers: DEFAULT_PROSE_MARKERS,
        });
        expect(next).toEqual({
            value: '**',
            selectionStart: 1,
            selectionEnd: 1,
        });
    });

    it('wraps the selection', () => {
        const next = resolveAutoPairAction({
            key: '"',
            value: 'say hi',
            selectionStart: 4,
            selectionEnd: 6,
            markers: DEFAULT_PROSE_MARKERS,
        });
        expect(next).toEqual({
            value: 'say "hi"',
            selectionStart: 5,
            selectionEnd: 7,
        });
    });

    it('skips over an existing closer', () => {
        const next = resolveAutoPairAction({
            key: '"',
            value: '""',
            selectionStart: 1,
            selectionEnd: 1,
            markers: DEFAULT_PROSE_MARKERS,
        });
        expect(next).toEqual({
            value: '""',
            selectionStart: 2,
            selectionEnd: 2,
        });
    });

    it('deletes an empty pair on backspace', () => {
        const next = resolveAutoPairAction({
            key: 'Backspace',
            value: '**',
            selectionStart: 1,
            selectionEnd: 1,
            markers: DEFAULT_PROSE_MARKERS,
        });
        expect(next).toEqual({
            value: '',
            selectionStart: 0,
            selectionEnd: 0,
        });
    });

    it('pairs parentheses', () => {
        const next = resolveAutoPairAction({
            key: '(',
            value: '',
            selectionStart: 0,
            selectionEnd: 0,
            markers: DEFAULT_PROSE_MARKERS,
        });
        expect(next).toEqual({
            value: '()',
            selectionStart: 1,
            selectionEnd: 1,
        });
    });

    it('does not pair apostrophe mid-word', () => {
        const next = resolveAutoPairAction({
            key: "'",
            value: 'it',
            selectionStart: 2,
            selectionEnd: 2,
            markers: { ...DEFAULT_PROSE_MARKERS, thought: "'" },
        });
        expect(next).toBeNull();
    });

    it('uses curly dialogue markers when typing ASCII quote', () => {
        const next = resolveAutoPairAction({
            key: '"',
            value: '',
            selectionStart: 0,
            selectionEnd: 0,
            markers: { ...DEFAULT_PROSE_MARKERS, dialogue: '\u201c...\u201d' },
        });
        expect(next).toEqual({
            value: '\u201c\u201d',
            selectionStart: 1,
            selectionEnd: 1,
        });
    });

    it('skips over curly close when typing ASCII quote again', () => {
        const next = resolveAutoPairAction({
            key: '"',
            value: '\u201c\u201d',
            selectionStart: 1,
            selectionEnd: 1,
            markers: { ...DEFAULT_PROSE_MARKERS, dialogue: '\u201c...\u201d' },
        });
        expect(next).toEqual({
            value: '\u201c\u201d',
            selectionStart: 2,
            selectionEnd: 2,
        });
    });
});
