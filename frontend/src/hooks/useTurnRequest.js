import { useState, useCallback, useRef, useEffect } from 'react';

/**
 * How long a turn may stay silent. Restarted by every piece of the reply, so a long
 * reply is never cut. A slow local model can need minutes before its first word.
 */
const TURN_IDLE_MS = 600000;

/** AbortSignal helper with timeout + optional parent abort linkage. `restart` winds the clock back. */
export function initFetchSignal(ms, parentSignal, message = 'Init timed out') {
    const ac = new AbortController();
    const arm = () => setTimeout(() => ac.abort(new DOMException(message, 'TimeoutError')), ms);
    let timer = arm();
    const onParentAbort = () => ac.abort(parentSignal.reason);
    if (parentSignal) {
        if (parentSignal.aborted) onParentAbort();
        else parentSignal.addEventListener('abort', onParentAbort, { once: true });
    }
    return {
        signal: ac.signal,
        restart: () => {
            clearTimeout(timer);
            timer = arm();
        },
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
        const handle = initFetchSignal(
            TURN_IDLE_MS,
            ac.signal,
            'The model sent nothing for 10 minutes, so this reply was stopped.',
        );
        return {
            signal: handle.signal,
            keepAlive: handle.restart,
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