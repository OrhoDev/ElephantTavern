import { describe, expect, it } from 'vitest';
import {
    mergeSlicePagination,
    normalizeTurnPagination,
    prependNormalizedTurns,
    turnEngineNo,
} from './turnPagination.js';

function fakeNormalize(row) {
    return { ...row, normalized: true };
}

describe('turnPagination', () => {
    it('normalizes API pagination shape', () => {
        expect(normalizeTurnPagination({ total: 10, first_turn_no: 3, has_older: true })).toEqual({
            total: 10,
            firstTurnNo: 3,
            hasOlder: true,
        });
    });

    it('prepends older turns without duplicates', () => {
        const existing = [{ turn: 3 }, { turn: 4 }];
        const older = [{ turn: 1, user_input: 'a' }, { turn: 2, user_input: 'b' }, { turn: 3, user_input: 'dup' }];
        const merged = prependNormalizedTurns(existing, older, fakeNormalize);
        expect(merged.map((t) => turnEngineNo(t))).toEqual([1, 2, 3, 4]);
        expect(merged[0].normalized).toBe(true);
    });

    it('mergeSlicePagination updates firstTurnNo', () => {
        const next = mergeSlicePagination(
            { total: 20, first_turn_no: 10, has_older: true },
            { first_turn_no: 5, has_older: true },
        );
        expect(next.firstTurnNo).toBe(5);
        expect(next.hasOlder).toBe(true);
    });
});
