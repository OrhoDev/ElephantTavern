import { useCallback, useEffect, useRef } from 'react';
import { useSpring, animated } from '@react-spring/web';
import { useDrag } from '@use-gesture/react';
import { SPRING_SNAPPY } from '../../springs';

const SPRING_SCROLL_MEMORY = new Map();

/**
 * Springy scroll via transform (not native scroll). Do not use on chat transcript.
 * @param {'x' | 'y'} axis
 */
export default function SpringScrollList({
    axis = 'y',
    className = '',
    style,
    onWheel,
    dragEnabled = true,
    memoryKey = '',
    children,
}) {
    const containerRef = useRef(null);
    const remembered = memoryKey ? Number(SPRING_SCROLL_MEMORY.get(memoryKey) || 0) : 0;
    const scrollRef = useRef(remembered);
    const [{ pos }, api] = useSpring(() => ({ pos: remembered, config: SPRING_SNAPPY }));

    const storePos = useCallback(
        (value) => {
            if (memoryKey) SPRING_SCROLL_MEMORY.set(memoryKey, value);
        },
        [memoryKey],
    );

    const clampPos = useCallback((next) => {
        const el = containerRef.current;
        const inner = el?.firstElementChild;
        let max = 0;
        if (el && inner) {
            max = Math.max(
                0,
                axis === 'x' ? inner.scrollWidth - el.clientWidth : inner.scrollHeight - el.clientHeight,
            );
        }
        return Math.max(0, Math.min(next, max));
    }, [axis]);

    const handleWheel = useCallback(
        (e) => {
            onWheel?.(e);
            if (axis === 'x') {
                const el = containerRef.current;
                const inner = el?.firstElementChild;
                const max = el && inner ? Math.max(0, inner.scrollWidth - el.clientWidth) : 0;
                /* No real horizontal overflow — do not capture wheel (page can scroll). */
                if (max < 1) return;

                /*
                 * Most mouse wheels are vertical-only. Mapping deltaY into horizontal scroll was
                 * stealing vertical page scroll even over empty rail area next to a short strip.
                 * Let vertical wheel bubble to the page; use horizontal delta (trackpad) or
                 * Shift+vertical wheel for shelf motion.
                 */
                const verticalIntent =
                    !e.shiftKey && Math.abs(e.deltaY) >= Math.abs(e.deltaX);
                if (verticalIntent) return;

                let delta;
                if (e.shiftKey) {
                    delta = e.deltaY;
                } else {
                    delta = Math.abs(e.deltaX) > Math.abs(e.deltaY) ? e.deltaX : e.deltaY;
                }
                if (Math.abs(delta) < 0.01) return;
                const next = clampPos(scrollRef.current + delta);
                if (next === scrollRef.current) return;
                e.preventDefault();
                e.stopPropagation();
                scrollRef.current = next;
                storePos(next);
                api.start({ pos: next });
                return;
            }
            if (axis === 'y') {
                e.preventDefault();
                e.stopPropagation();
                const delta = Math.abs(e.deltaY) >= Math.abs(e.deltaX) ? e.deltaY : e.deltaX;
                const next = clampPos(scrollRef.current + delta);
                scrollRef.current = next;
                storePos(next);
                api.start({ pos: next });
            }
        },
        [axis, api, clampPos, onWheel, storePos],
    );

    useEffect(() => {
        const el = containerRef.current;
        if (!el) return undefined;
        const nativeWheel = (evt) => {
            handleWheel(evt);
        };
        // Capture + passive:false guarantees preventDefault works before parent scroll hosts.
        el.addEventListener('wheel', nativeWheel, { passive: false, capture: true });
        return () => {
            el.removeEventListener('wheel', nativeWheel, { capture: true });
        };
    }, [handleWheel]);

    const bind = useDrag(
        ({ delta, last, memo = scrollRef.current }) => {
            const d = axis === 'x' ? delta[0] : delta[1];
            const next = memo - d;
            const clamped = clampPos(next);
            api.start({ pos: clamped, immediate: !last });
            if (last) {
                scrollRef.current = clamped;
                storePos(clamped);
            }
            return memo;
        },
        { axis, filterTaps: true },
    );

    const transform =
        axis === 'x'
            ? pos.to((p) => `translateX(${-p}px)`)
            : pos.to((p) => `translateY(${-p}px)`);

    return (
        <div
            {...(dragEnabled ? bind() : {})}
            ref={containerRef}
            className={className}
            style={{
                ...style,
                overflow: 'hidden',
                cursor: dragEnabled ? 'grab' : 'default',
                /* Horizontal rail: allow vertical touch/scroll to reach the page; drag still works for panning. */
                touchAction: axis === 'x' ? 'pan-y pinch-zoom' : dragEnabled ? 'none' : 'auto',
                overscrollBehavior: axis === 'x' ? 'auto' : 'contain',
            }}
        >
            <animated.div style={{ transform, willChange: 'transform' }}>{children}</animated.div>
        </div>
    );
}
