import { describe, expect, it } from 'vitest';
import { tokenizeProseRich } from './ProseColored.jsx';

function kinds(src) {
    return tokenizeProseRich(src).map((s) => ({ type: s.type, text: s.text }));
}

describe('tokenizeProseRich single-quoted thought', () => {
    it('keeps both thoughts when the first contains a contraction apostrophe', () => {
        const src =
            "the closed door. 'Yeah, won't be long,' she thought, her internal monologue heavy with cynicism, 'Just until he passes out from exhaustion, man.'";
        const segs = kinds(src);
        const thoughts = segs.filter((s) => s.type === 'squote');
        expect(thoughts.map((s) => s.text)).toEqual([
            "Yeah, won't be long,",
            'Just until he passes out from exhaustion, man.',
        ]);
        expect(segs.some((s) => s.type === 'plain' && /she thought/.test(s.text))).toBe(true);
    });

    it('does not treat possessives as thought wrappers', () => {
        const segs = kinds("Kim's office lamp.");
        expect(segs.filter((s) => s.type === 'squote')).toEqual([]);
        expect(segs.map((s) => s.text).join('')).toBe("Kim's office lamp.");
    });

    it('still styles a thought that contains I\'ll', () => {
        const segs = kinds("'I'll kill him' I thought.");
        expect(segs.filter((s) => s.type === 'squote').map((s) => s.text)).toEqual(["I'll kill him"]);
    });
});
