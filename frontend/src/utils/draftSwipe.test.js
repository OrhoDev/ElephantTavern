import { describe, expect, it } from 'vitest';
import { resolveDraftSwipe, swipeTargetIsInteractive } from './draftSwipe.js';

describe('resolveDraftSwipe', () => {
    it('advances on a left swipe and goes back on a right swipe', () => {
        expect(resolveDraftSwipe({ dx: -60, dy: 4, canNext: true, canPrev: true })).toBe('next');
        expect(resolveDraftSwipe({ dx: 60, dy: -6, canNext: true, canPrev: true })).toBe('prev');
    });

    it('ignores short or mostly-vertical moves', () => {
        expect(resolveDraftSwipe({ dx: -20, dy: 2, canNext: true })).toBeNull();
        expect(resolveDraftSwipe({ dx: -80, dy: 90, canNext: true })).toBeNull();
    });

    it('does not fire when busy, on a control, or while selecting text', () => {
        expect(resolveDraftSwipe({ dx: -70, dy: 0, canNext: true, busy: true })).toBeNull();
        expect(resolveDraftSwipe({ dx: -70, dy: 0, canNext: true, fromInteractive: true })).toBeNull();
        expect(resolveDraftSwipe({ dx: -70, dy: 0, canNext: true, selectingText: true })).toBeNull();
    });

    it('stays put at the ends', () => {
        expect(resolveDraftSwipe({ dx: 70, dy: 0, canPrev: false, canNext: true })).toBeNull();
        expect(resolveDraftSwipe({ dx: -70, dy: 0, canPrev: true, canNext: false })).toBeNull();
    });
});

describe('swipeTargetIsInteractive', () => {
    it('treats buttons as interactive', () => {
        const button = { closest: (sel) => (sel.includes('button') ? button : null) };
        expect(swipeTargetIsInteractive(button)).toBe(true);
        expect(swipeTargetIsInteractive(null)).toBe(false);
    });
});
