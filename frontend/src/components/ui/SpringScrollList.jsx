import { useCallback, useRef } from 'react';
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
            if (axis === 'x' && Math.abs(e.deltaY) >= Math.abs(e.deltaX)) {
                e.preventDefault();
                const next = clampPos(scrollRef.current + e.deltaY);
                scrollRef.current = next;
                storePos(next);
                api.start({ pos: next });
                return;
            }
            if (axis === 'y') {
                e.preventDefault();
                const delta = Math.abs(e.deltaY) >= Math.abs(e.deltaX) ? e.deltaY : e.deltaX;
                const next = clampPos(scrollRef.current + delta);
                scrollRef.current = next;
                storePos(next);
                api.start({ pos: next });
            }
        },
        [axis, api, clampPos, onWheel, storePos],
    );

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
            onWheel={handleWheel}
            style={{
                ...style,
                overflow: 'hidden',
                cursor: dragEnabled ? 'grab' : 'default',
                touchAction: dragEnabled ? 'none' : 'auto',
            }}
        >
            <animated.div style={{ transform, willChange: 'transform' }}>{children}</animated.div>
        </div>
    );
}
