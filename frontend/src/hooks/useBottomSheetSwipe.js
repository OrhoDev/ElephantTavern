import { useCallback, useEffect, useRef } from 'react';
import { useSpring } from '@react-spring/web';

const DISMISS_PX = 88;

/**
 * Vertical drag on a phone bottom sheet; pairs with the sheet open/close spring.
 */
export function useBottomSheetSwipe({ enabled, open, onDismiss }) {
    const [{ dragY }, api] = useSpring(() => ({ dragY: 0 }));
    const startYRef = useRef(0);
    const draggingRef = useRef(false);
    const lastDragRef = useRef(0);
    const reducedMotionRef = useRef(false);

    useEffect(() => {
        if (typeof window === 'undefined') return undefined;
        const mq = window.matchMedia('(prefers-reduced-motion: reduce)');
        const sync = () => {
            reducedMotionRef.current = mq.matches;
        };
        sync();
        mq.addEventListener('change', sync);
        return () => mq.removeEventListener('change', sync);
    }, []);

    useEffect(() => {
        if (open) api.start({ dragY: 0, immediate: true });
    }, [open, api]);

    const onTouchStart = useCallback(
        (e) => {
            if (!enabled || !open) return;
            const t = e.touches?.[0];
            if (!t) return;
            startYRef.current = t.clientY;
            draggingRef.current = true;
        },
        [enabled, open],
    );

    const onTouchMove = useCallback(
        (e) => {
            if (!enabled || !open || !draggingRef.current) return;
            const t = e.touches?.[0];
            if (!t) return;
            const dy = Math.max(0, t.clientY - startYRef.current);
            lastDragRef.current = dy;
            if (dy > 4) e.preventDefault();
            api.start({ dragY: dy, immediate: true });
        },
        [enabled, open, api],
    );

    const onTouchEnd = useCallback(() => {
        if (!draggingRef.current) return;
        draggingRef.current = false;
        const y = lastDragRef.current;
        if (y >= DISMISS_PX) {
            api.start({ dragY: 0, immediate: true });
            onDismiss?.();
            return;
        }
        api.start({ dragY: 0, config: reducedMotionRef.current ? { duration: 0 } : undefined });
    }, [api, onDismiss]);

    const onTouchCancel = useCallback(() => {
        draggingRef.current = false;
        api.start({ dragY: 0 });
    }, [api]);

    return {
        dragY,
        bind: {
            onTouchStart,
            onTouchMove,
            onTouchEnd,
            onTouchCancel,
        },
    };
}
