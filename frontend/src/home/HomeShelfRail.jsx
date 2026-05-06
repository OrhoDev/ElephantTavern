import { useEffect, useRef } from 'react';

/**
 * Native overflow-x rail for Home shelves: vertical mouse wheel scrolls horizontally
 * only while there is overflow and only when it actually moves the strip (edges still bubble to the page).
 */
export default function HomeShelfRail({ className = '', children }) {
    const ref = useRef(null);

    useEffect(() => {
        const el = ref.current;
        if (!el) return;

        const onWheel = (e) => {
            const max = el.scrollWidth - el.clientWidth;
            if (max <= 0) return;
            /* Strong horizontal delta: let the browser handle (trackpads). */
            if (Math.abs(e.deltaX) >= Math.abs(e.deltaY)) return;

            const next = el.scrollLeft + e.deltaY;
            const clamped = Math.max(0, Math.min(next, max));
            if (clamped !== el.scrollLeft) {
                el.scrollLeft = clamped;
                e.preventDefault();
            }
        };

        el.addEventListener('wheel', onWheel, { passive: false });
        return () => el.removeEventListener('wheel', onWheel);
    }, []);

    return (
        <div ref={ref} className={className}>
            {children}
        </div>
    );
}
