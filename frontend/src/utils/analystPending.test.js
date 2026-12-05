import { describe, expect, it } from 'vitest';
import {
    globalAnalystPendingStrip,
    isDeferredAnalystDiagnostics,
    liveAnalystStillPending,
    locationAnalystPending,
    nextAnalystPollDelayMs,
    timeAnalystPending,
} from './analystPending';

describe('isDeferredAnalystDiagnostics', () => {
    it('is true for the queued stub', () => {
        expect(isDeferredAnalystDiagnostics({
            analyst_pipeline: { deferred: true, reason: 'queued_background' },
        })).toBe(true);
    });

    it('is false once the pipeline has a terminal status', () => {
        expect(isDeferredAnalystDiagnostics({
            analyst_pipeline: { deferred: true, status: 'success' },
        })).toBe(false);
        expect(isDeferredAnalystDiagnostics({
            analyst_pipeline: { status: 'skipped' },
        })).toBe(false);
    });

    it('does not imply sync vitals must wait — deferred only covers analyst writes', () => {
        // Contract: HUD consumers apply characters/global_inventory from the turn
        // payload even when this returns true (regen would otherwise keep prior HP).
        expect(isDeferredAnalystDiagnostics({
            analyst_pipeline: { deferred: true, reason: 'queued_background' },
            vitals_applied: { 'ren carver': ['hp'] },
        })).toBe(true);
    });
});

describe('nextAnalystPollDelayMs', () => {
    it('starts near TTFT and caps at 2s', () => {
        expect(nextAnalystPollDelayMs(0)).toBe(280);
        expect(nextAnalystPollDelayMs(1)).toBeGreaterThan(280);
        expect(nextAnalystPollDelayMs(8)).toBe(2000);
    });
});

describe('liveAnalystStillPending', () => {
    it('trusts the worker busy flag', () => {
        expect(liveAnalystStillPending({ pending_analyst: true })).toBe(true);
        expect(liveAnalystStillPending({
            pending_analyst: false,
            analyst: { status: 'success', deferred_state_merged: true },
        })).toBe(false);
    });

    it('does not stay pending on a leftover queued stub after the worker is idle', () => {
        expect(liveAnalystStillPending({
            pending_analyst: false,
            analyst: { status: 'pending', pending: true, deferred: true },
        })).toBe(false);
        expect(liveAnalystStillPending({
            pending_analyst: false,
            analyst: { status: 'success', pending: false, deferred_state_merged: true },
        })).toBe(false);
    });
});

describe('locationAnalystPending', () => {
    it('is off when the scene pin is on', () => {
        expect(locationAnalystPending({ analystPending: true, lockLocation: true })).toBe(false);
        expect(locationAnalystPending({ loading: true, lockLocation: true })).toBe(false);
        expect(locationAnalystPending({ analystPending: true, lockLocation: false })).toBe(true);
    });
});

describe('timeAnalystPending', () => {
    it('is off when the time pin is on', () => {
        expect(timeAnalystPending({ analystPending: true, lockTime: true })).toBe(false);
        expect(timeAnalystPending({ loading: true, lockTime: true })).toBe(false);
        expect(timeAnalystPending({ analystPending: true, lockTime: false })).toBe(true);
    });
});

describe('globalAnalystPendingStrip', () => {
    it('hides when both pins are on', () => {
        expect(globalAnalystPendingStrip({
            analystPending: true,
            lockTime: true,
            lockLocation: true,
        })).toBe(false);
        expect(globalAnalystPendingStrip({
            analystPending: true,
            lockTime: true,
            lockLocation: false,
        })).toBe(true);
    });
});
