import { describe, expect, it } from 'vitest';
import {
    coerceErrorText,
    describeApiError,
    errorFromResponseBody,
    isUserAbortError,
    shouldRetryRegenAsJson,
} from './apiError.js';

describe('apiError', () => {
    it('flattens FastAPI detail strings and arrays', () => {
        expect(coerceErrorText('quota exceeded')).toBe('quota exceeded');
        expect(errorFromResponseBody({ detail: 'Gemini 429 RESOURCE_EXHAUSTED' }, 500)).toBe(
            'Gemini 429 RESOURCE_EXHAUSTED',
        );
        expect(
            errorFromResponseBody({ detail: [{ msg: 'Field required' }, { msg: 'bad' }] }, 422),
        ).toBe('Field required\nbad');
    });

    it('does not stringify as [object Object]', () => {
        const err = new Error('[object Object]');
        err.detail = { msg: 'Payment required to access this resource.' };
        expect(describeApiError(err)).toBe('Payment required to access this resource.');
    });

    it('skips JSON regen retry on quota / provider failures', () => {
        expect(shouldRetryRegenAsJson({ busy: true })).toBe(false);
        expect(shouldRetryRegenAsJson(new Error('API Error: 429 RESOURCE_EXHAUSTED'))).toBe(false);
        expect(shouldRetryRegenAsJson(new Error("[All providers failed for task 'narrator']"))).toBe(
            false,
        );
        expect(shouldRetryRegenAsJson(new Error('Failed to fetch'))).toBe(false);
        expect(shouldRetryRegenAsJson(new Error('Unexpected NDJSON line'))).toBe(true);
    });

    it('treats Stop/abort as non-retryable, not a timeout', () => {
        const abort = new Error('The user aborted a request.');
        abort.name = 'AbortError';
        expect(isUserAbortError(abort)).toBe(true);
        expect(shouldRetryRegenAsJson(abort)).toBe(false);

        const timeout = new Error('Init timed out');
        timeout.name = 'TimeoutError';
        expect(isUserAbortError(timeout)).toBe(false);
    });
});
