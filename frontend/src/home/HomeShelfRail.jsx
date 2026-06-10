import { useEffect, useRef } from 'react';

// Home shelf — map vertical wheel to horizontal scroll when overflowing
export default function HomeShelfRail({ className = '', children }) {
    const ref = useRef(null);

    useEffect(() => {
        const el = ref.current;
        if (!el) return;

        const onWheel = (e) => {
            const max = el.scrollWidth - el.clientWidth;
            if (max <= 0) return;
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
