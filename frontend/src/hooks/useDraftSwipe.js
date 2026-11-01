import { useCallback, useRef } from 'react';
import {
    hasNonemptyTextSelection,
    resolveDraftSwipe,
    swipeTargetIsInteractive,
} from '../utils/draftSwipe';

/**
 * Horizontal swipe on the latest AI reply to cycle drafts (phones).
 * Vertical scroll stays with the chat; buttons and text selection win.
 */
export function useDraftSwipe({
    enabled = false,
    busy = false,
    canPrev = false,
    canNext = false,
    onPrev = null,
    onNext = null,
} = {}) {
    const startRef = useRef(null);

    const onTouchStart = useCallback((event) => {
        if (!enabled) return;
        if (event.touches && event.touches.length > 1) {
            startRef.current = null;
            return;
        }
        const touch = event.changedTouches?.[0] || event.touches?.[0];
        if (!touch) return;
        startRef.current = {
            x: touch.clientX,
            y: touch.clientY,
            interactive: swipeTargetIsInteractive(event.target),
        };
    }, [enabled]);

    const onTouchEnd = useCallback((event) => {
        const start = startRef.current;
        startRef.current = null;
        if (!enabled || !start) return;
        if (event.touches && event.touches.length > 0) return;
        const touch = event.changedTouches?.[0];
        if (!touch) return;
        const action = resolveDraftSwipe({
            dx: touch.clientX - start.x,
            dy: touch.clientY - start.y,
            canPrev,
            canNext,
            busy,
            fromInteractive: start.interactive,
            selectingText: hasNonemptyTextSelection(),
        });
        if (action === 'prev') onPrev?.();
        if (action === 'next') onNext?.();
    }, [busy, canNext, canPrev, enabled, onNext, onPrev]);

    const onTouchCancel = useCallback(() => {
        startRef.current = null;
    }, []);

    return {
        enabled: Boolean(enabled),
        bind: enabled
            ? { onTouchStart, onTouchEnd, onTouchCancel }
            : {},
    };
}
