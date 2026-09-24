/** Pull a readable string out of fetch failures / FastAPI `{detail}` bodies. */

export function coerceErrorText(value) {
    if (value == null) return '';
    if (typeof value === 'string') return value.trim();
    if (typeof value === 'number' || typeof value === 'boolean') return String(value);
    if (Array.isArray(value)) {
        return value.map((item) => coerceErrorText(item)).filter(Boolean).join('\n');
    }
    if (typeof value === 'object') {
        if (typeof value.msg === 'string' && value.msg.trim()) return value.msg.trim();
        if (typeof value.message === 'string' && value.message.trim()) return value.message.trim();
        if (typeof value.detail === 'string' && value.detail.trim()) return value.detail.trim();
        if (value.detail != null && value.detail !== value) {
            const nested = coerceErrorText(value.detail);
            if (nested) return nested;
        }
        try {
            return JSON.stringify(value);
        } catch {
            return '';
        }
    }
    return String(value).trim();
}

export function errorFromResponseBody(data, status) {
    const text = coerceErrorText(data?.detail ?? data?.error ?? data?.message);
    if (text && text !== '[object Object]') return text;
    return status ? `HTTP ${status}` : '';
}

export function describeApiError(err, fallback = 'Request failed') {
    if (err == null || err === '') return fallback;
    if (typeof err === 'string') return err.trim() || fallback;
    const fromBody = errorFromResponseBody(err, err?.status);
    if (fromBody && !/^HTTP \d+$/.test(fromBody)) return fromBody;
    const msg = coerceErrorText(err?.message);
    if (msg && msg !== '[object Object]') return msg;
    if (fromBody) return fromBody;
    return fallback;
}

/** User hit Stop (AbortController). Timeouts are not user aborts. */
export function isUserAbortError(err) {
    if (!err) return false;
    if (err.name === 'TimeoutError') return false;
    if (err.name === 'AbortError') return true;
    const msg = String(err.message || '');
    if (/timed out|TimeoutError/i.test(msg)) return false;
    return /The user aborted a request|The operation was aborted/i.test(msg);
}

/** Stream already reported a provider/quota failure — don't burn another JSON regen. */
export function shouldRetryRegenAsJson(err) {
    if (err?.busy) return false;
    if (isUserAbortError(err)) return false;
    const msg = String(err?.message || '');
    if (!msg) return true;
    if (/ended without a result|abort|Failed to fetch|network/i.test(msg)) return false;
    if (
        /quota|rate limit|429|402|payment required|RESOURCE_EXHAUSTED|All providers failed|API Error:|Routing error|Narrator returned empty/i.test(
            msg,
        )
    ) {
        return false;
    }
    return true;
}
