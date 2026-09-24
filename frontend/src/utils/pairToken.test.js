import { describe, expect, it } from 'vitest';
import { isHostBrowser, pairingRequiredHere, readPairToken, writePairToken } from './pairToken';

function loc(hostname) {
    return { hostname };
}

describe('pairingRequiredHere', () => {
    it('does not require a pair on loopback', () => {
        expect(isHostBrowser(loc('localhost'))).toBe(true);
        expect(pairingRequiredHere(loc('localhost'))).toBe(false);
        expect(pairingRequiredHere(loc('127.0.0.1'))).toBe(false);
        expect(pairingRequiredHere(loc('::1'))).toBe(false);
    });

    it('requires a pair on any non-loopback hostname', () => {
        expect(pairingRequiredHere(loc('192.168.1.20'))).toBe(true);
        expect(pairingRequiredHere(loc('10.0.0.8'))).toBe(true);
        expect(pairingRequiredHere(loc('my-pc.local'))).toBe(true);
        expect(pairingRequiredHere(loc('2600:1700::1'))).toBe(true);
    });
});

describe('writePairToken', () => {
    it('stores the token in localStorage and does not write a JS cookie', () => {
        const store = {};
        const cookies = [];
        globalThis.localStorage = {
            getItem: (k) => (Object.prototype.hasOwnProperty.call(store, k) ? store[k] : ''),
            setItem: (k, v) => {
                store[k] = String(v);
            },
            removeItem: (k) => {
                delete store[k];
            },
        };
        globalThis.document = {
            get cookie() {
                return cookies.join('; ');
            },
            set cookie(value) {
                cookies.push(String(value));
            },
        };
        writePairToken('secret-token');
        expect(readPairToken()).toBe('secret-token');
        const joined = cookies.join('; ');
        expect(joined).not.toMatch(/et_pair=secret-token/);
        expect(joined).toMatch(/Max-Age=0/);
    });
});
