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

/**
 * Read an NDJSON turn/regenerate stream.
 * @param {ReadableStreamDefaultReader<Uint8Array>} reader
 * @param {{
 *   onPanels?: (panels: object[]) => void,
 *   onComplete?: (evt: object) => void,
 *   extractStreamingNarration?: (raw: string) => string,
 * }} handlers
 */
export async function consumeTurnNdjsonStream(reader, handlers = {}) {
    const {
        onPanels,
        onComplete,
        extractStreamingNarration,
    } = handlers;
    const decoder = new TextDecoder();
    let buffer = '';
    let rawStreamText = '';
    let streamPanels = [];

    const publish = () => {
        onPanels?.(streamPanels.map((p) => ({ ...p })));
    };

    const upsertStreamPanel = (panel) => {
        if (!panel) return;
        const idx = panel.id
            ? streamPanels.findIndex((p) => p.id === panel.id && p.type === panel.type)
            : -1;
        if (idx >= 0) {
            streamPanels[idx] = { ...streamPanels[idx], ...panel };
        } else {
            streamPanels = [...streamPanels, { ...panel }];
        }
        publish();
    };

    while (true) {
        const { done, value } = await reader.read();
        if (done) break;
        buffer += decoder.decode(value, { stream: true });
        const lines = buffer.split('\n');
        buffer = lines.pop() || '';
        for (const line of lines) {
            const trimmed = line.trim();
            if (!trimmed) continue;
            let evt;
            try {
                evt = JSON.parse(trimmed);
            } catch {
                continue;
            }
            if (evt.type === 'narration_delta' && evt.text) {
                const last = streamPanels[streamPanels.length - 1];
                if (last?.type === 'narration') {
                    last.text = `${last.text || ''}${evt.text}`;
                } else {
                    streamPanels = [...streamPanels, { type: 'narration', text: evt.text }];
                }
                publish();
            } else if (evt.type === 'marker' && evt.panel) {
                upsertStreamPanel(evt.panel);
            } else if (evt.type === 'dialogue_fill' && evt.panel) {
                upsertStreamPanel(evt.panel);
            } else if (evt.type === 'beat' && evt.panel) {
                streamPanels = [...streamPanels, evt.panel];
                publish();
            } else if (evt.type === 'chunk' && evt.text) {
                rawStreamText += evt.text;
                const visible = extractStreamingNarration
                    ? (extractStreamingNarration(rawStreamText) || rawStreamText.trim())
                    : rawStreamText.trim();
                streamPanels = visible ? [{ type: 'narration', text: visible }] : [];
                publish();
            } else if (evt.type === 'sync_complete' || evt.type === 'error') {
                onComplete?.(evt);
            }
        }
    }
}
