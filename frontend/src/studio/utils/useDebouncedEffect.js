import { useEffect, useRef } from 'react';

/** Run callback after deps settle (trailing debounce). */
export function useDebouncedEffect(callback, deps, delayMs = 750) {
    const cbRef = useRef(callback);
    cbRef.current = callback;
    useEffect(() => {
        const id = window.setTimeout(() => {
            void cbRef.current();
        }, delayMs);
        return () => window.clearTimeout(id);
        // eslint-disable-next-line react-hooks/exhaustive-deps
    }, deps);
}
