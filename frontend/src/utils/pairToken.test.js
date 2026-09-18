import { describe, expect, it } from 'vitest';
import { isHostBrowser, pairingRequiredHere } from './pairToken';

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
