/**
 * Consume NDJSON progress from POST /api/studio/analyst/world/stream.
 */
export async function consumeArchitectStream(reader, handlers = {}) {
    const decoder = new TextDecoder();
    let buffer = '';
    while (true) {
        const { done, value } = await reader.read();
        if (done) {
            break;
        }
        buffer += decoder.decode(value, { stream: true });
        const lines = buffer.split('\n');
        buffer = lines.pop() || '';
        for (const line of lines) {
            const trimmed = line.trim();
            if (!trimmed) {
                continue;
            }
            let event;
            try {
                event = JSON.parse(trimmed);
            } catch {
                continue;
            }
            const phase = String(event?.phase || '');
            if (phase === 'done') {
                handlers.onDone?.(event.result);
            } else if (phase === 'error') {
                handlers.onError?.(String(event.message || 'Architect failed'));
            } else {
                handlers.onProgress?.(event);
            }
        }
    }
    if (buffer.trim()) {
        try {
            const event = JSON.parse(buffer.trim());
            if (event?.phase === 'done') {
                handlers.onDone?.(event.result);
            }
        } catch {
            // ignore trailing partial line
        }
    }
}
