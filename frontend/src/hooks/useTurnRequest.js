import { useState, useCallback, useRef, useEffect } from 'react';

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

/**
 * Turn HTTP lifecycle: abort/supersede, generation counter, shared abort ref.
 */
export function useTurnRequest({ abortSuggestRequest } = {}) {
    const [generating, setGenerating] = useState(false);
    const turnAbortRef = useRef(null);
    const turnReqGenRef = useRef(0);

    const abortTurnRequest = useCallback(() => {
        turnAbortRef.current?.abort();
    }, []);

    const supersedeTurnRequest = useCallback(() => {
        abortTurnRequest();
        abortSuggestRequest?.();
        turnAbortRef.current = null;
        turnReqGenRef.current += 1;
        setGenerating(false);
    }, [abortTurnRequest, abortSuggestRequest]);

    const beginTurnRequest = useCallback(() => {
        abortTurnRequest();
        abortSuggestRequest?.();
        const ac = new AbortController();
        turnAbortRef.current = ac;
        const gen = ++turnReqGenRef.current;
        setGenerating(true);
        const handle = initFetchSignal(180000, ac.signal);
        return {
            signal: handle.signal,
            isCurrent: () => turnReqGenRef.current === gen,
            dispose: () => {
                handle.cancel();
                if (turnAbortRef.current === ac) turnAbortRef.current = null;
                if (turnReqGenRef.current === gen) setGenerating(false);
            },
        };
    }, [abortTurnRequest, abortSuggestRequest]);

    const stopTurn = useCallback(() => {
        turnAbortRef.current?.abort();
    }, []);

    useEffect(() => () => {
        turnAbortRef.current?.abort();
    }, []);

    return {
        generating,
        setGenerating,
        turnAbortRef,
        turnReqGenRef,
        abortTurnRequest,
        supersedeTurnRequest,
        beginTurnRequest,
        stopTurn,
    };
}