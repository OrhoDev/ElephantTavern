import { stripStreamingLedger } from './streamNarration';

const LS_STREAM_NARRATION = 'et_stream_narration';

/** Default on — fastest perceived response; disable in play settings if your provider lacks streaming. */
export function loadStreamNarrationPref() {
    try {
        const raw = localStorage.getItem(LS_STREAM_NARRATION);
        if (raw === '1' || raw === 'true') return true;
        if (raw === '0' || raw === 'false') return false;
    } catch {
        /* ignore */
    }
    return true;
}

export function saveStreamNarrationPref(enabled) {
    try {
        localStorage.setItem(LS_STREAM_NARRATION, enabled ? '1' : '0');
    } catch {
        /* ignore */
    }
}

export function getStreamNarrationEnabled() {
    return loadStreamNarrationPref();
}

/** Ignore late stream_phase events that would undo content_ready handoff. */
export function applyStreamPhaseToTurn(prevTurn, evt) {
    const phase = String(evt?.phase || '').trim() || 'dialogue';
    if (phase === 'finalizing') return prevTurn;
    const panelCount = Array.isArray(prevTurn?.panels) ? prevTurn.panels.length : 0;
    if (prevTurn?._isStreaming === false && panelCount > 0) return prevTurn;
    const msg = String(evt?.message || '').trim();
    return {
        ...prevTurn,
        _pending: true,
        _isStreaming: true,
        _streamPhase: phase,
        ...(msg ? { _streamStatus: msg } : {}),
    };
}

/**
 * Read an NDJSON turn/regenerate stream (prose-first: chunk + stream_clear).
 * Resolves true only when a sync_complete or error event was delivered.
 * A body that ends first resolves false — callers must not treat that as a committed turn.
 * @param {ReadableStreamDefaultReader<Uint8Array>} reader
 * @param {{
 *   onStreamText?: (text: string) => void,
 *   onStreamPhase?: (evt: object) => void,
 *   onStreamClear?: (evt: object) => void,
 *   onStatus?: (evt: object) => void,
 *   onContentReady?: (evt: object) => void,
 *   onPanels?: (panels: object[]) => void,
 *   onActivity?: () => void,
 *   onComplete?: (evt: object) => void,
 *   extractStreamingNarration?: (raw: string) => string,
 * }} handlers
 * @returns {Promise<boolean>}
 */
export async function consumeTurnNdjsonStream(reader, handlers = {}) {
    const {
        onStreamText,
        onStreamPhase,
        onStreamClear,
        onPanels,
        onComplete,
        extractStreamingNarration,
    } = handlers;
    const decoder = new TextDecoder();
    let buffer = '';
    let rawStreamText = '';
    let deliveredTerminal = false;

    const publishText = () => {
        // Plain prose has no <narration> wrapper, so the fallback needs the cut too.
        const fallback = stripStreamingLedger(rawStreamText).trim();
        const visible = extractStreamingNarration
            ? (extractStreamingNarration(rawStreamText) || fallback)
            : fallback;
        if (onStreamText) {
            onStreamText(visible);
            return;
        }
        onPanels?.(visible ? [{ type: 'narration', text: visible }] : []);
    };

    const handleLine = (line) => {
        const trimmed = line.trim();
        if (!trimmed) return;
        let evt;
        try {
            evt = JSON.parse(trimmed);
        } catch {
            return;
        }
        if (evt.type === 'chunk' && evt.text) {
            rawStreamText += evt.text;
            publishText();
        } else if (evt.type === 'stream_clear' || evt.type === 'narration_clear') {
            rawStreamText = '';
            if (onStreamClear) {
                onStreamClear(evt);
            } else {
                publishText();
            }
        } else if (evt.type === 'stream_phase') {
            onStreamPhase?.(evt);
        } else if (evt.type === 'content_ready') {
            handlers.onContentReady?.(evt);
        } else if (evt.type === 'status' && evt.message) {
            handlers.onStatus?.(evt);
        } else if (evt.type === 'sync_complete' || evt.type === 'error') {
            deliveredTerminal = true;
            onComplete?.(evt);
        }
    };

    while (true) {
        const { done, value } = await reader.read();
        if (done) break;
        handlers.onActivity?.();
        buffer += decoder.decode(value, { stream: true });
        const lines = buffer.split('\n');
        buffer = lines.pop() || '';
        for (const line of lines) handleLine(line);
    }
    buffer += decoder.decode();
    if (buffer.trim()) handleLine(buffer);
    return deliveredTerminal;
}
