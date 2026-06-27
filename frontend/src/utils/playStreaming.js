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
