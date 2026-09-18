import { describe, expect, it, vi } from 'vitest';
import {
    DEFAULT_PROSE_COLORS,
    applyProseColorVars,
    isDefaultProseColors,
    normalizeProseColor,
    normalizeProseColors,
    parseProseColorHex,
    proseColorCssVars,
} from './proseColors';

describe('normalizeProseColor', () => {
    it('expands short hex and lowercases', () => {
        expect(normalizeProseColor('#AbC', '#000000')).toBe('#aabbcc');
        expect(normalizeProseColor('#E8B4A8', '#000000')).toBe('#e8b4a8');
    });

    it('falls back on invalid input', () => {
        expect(normalizeProseColor('red', DEFAULT_PROSE_COLORS.dialogue)).toBe(DEFAULT_PROSE_COLORS.dialogue);
        expect(normalizeProseColor('', DEFAULT_PROSE_COLORS.thought)).toBe(DEFAULT_PROSE_COLORS.thought);
    });
});

describe('parseProseColorHex', () => {
    it('returns null for incomplete hex while typing', () => {
        expect(parseProseColorHex('#')).toBeNull();
        expect(parseProseColorHex('#ff0')).toBe('#ffff00');
        expect(parseProseColorHex('#ff00')).toBeNull();
        expect(parseProseColorHex('not-a-color')).toBeNull();
    });
});

describe('normalizeProseColors', () => {
    it('fills missing roles from defaults', () => {
        expect(normalizeProseColors({ dialogue: '#ff0000' })).toEqual({
            dialogue: '#ff0000',
            thought: DEFAULT_PROSE_COLORS.thought,
            action: DEFAULT_PROSE_COLORS.action,
            emphasis: DEFAULT_PROSE_COLORS.emphasis,
        });
    });

    it('detects defaults', () => {
        expect(isDefaultProseColors(DEFAULT_PROSE_COLORS)).toBe(true);
        expect(isDefaultProseColors({ ...DEFAULT_PROSE_COLORS, dialogue: '#ffffff' })).toBe(false);
    });
});

describe('proseColorCssVars', () => {
    it('maps roles to CSS custom properties', () => {
        const vars = proseColorCssVars(DEFAULT_PROSE_COLORS);
        expect(vars['--prose-dialogue']).toBe(DEFAULT_PROSE_COLORS.dialogue);
        expect(vars['--prose-thought']).toBe(DEFAULT_PROSE_COLORS.thought);
        expect(vars['--prose-action']).toBe(DEFAULT_PROSE_COLORS.action);
        expect(vars['--prose-emphasis']).toBe(DEFAULT_PROSE_COLORS.emphasis);
    });

    it('applyProseColorVars writes onto a style host', () => {
        const setProperty = vi.fn();
        applyProseColorVars({ dialogue: '#abcdef' }, { style: { setProperty } });
        expect(setProperty).toHaveBeenCalledWith('--prose-dialogue', '#abcdef');
    });
});
