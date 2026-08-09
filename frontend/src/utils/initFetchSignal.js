/** AbortSignal helper with timeout + optional parent abort linkage. */
export function initFetchSignal(ms, parentSignal) {
    const ac = new AbortController();
    const timer = setTimeout(() => ac.abort(new DOMException('Init timed out', 'TimeoutError')), ms);
    const onParentAbort = () => ac.abort(parentSignal.reason);
    if (parentSignal) {
        if (parentSignal.aborted) onParentAbort();
        else parentSignal.addEventListener('abort', onParentAbort, { once: true });
    }
    return {
        signal: ac.signal,
        cancel: () => {
            clearTimeout(timer);
            if (parentSignal) parentSignal.removeEventListener('abort', onParentAbort);
        },
    };
}
