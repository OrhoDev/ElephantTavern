import { describe, expect, it } from 'vitest';
import cases from '../../../tests/fixtures/name_ids.json';
import { nameId, worldId } from './nameId';

describe('nameId', () => {
    it('gives the same id as the server', () => {
        for (const [name, id] of cases) expect(nameId(name, { word: 'character' })).toBe(id);
    });

    it('keeps names in other alphabets apart', () => {
        const ids = ['Мира', 'Мика', '綾', '彩', 'が', 'か', 'Ádám', 'Łukasz'].map((n) => nameId(n, { word: 'x' }));
        expect(new Set(ids).size).toBe(ids.length);
        for (const id of ids) expect(id).toMatch(/^[a-z0-9][a-z0-9_-]{0,63}$/);
        expect(nameId('Ж'.repeat(200) + 'a'.repeat(200)).length).toBeLessThanOrEqual(64);
    });

    it('makes a world id for any name, and keeps the plain ones as they were', () => {
        expect(worldId("Ash's  Town")).toBe('ashs_town');
        expect(worldId('Город Пепла')).toMatch(/^world_[0-9a-f]{8}$/);
        expect(worldId('Город 17')).toMatch(/^17_[0-9a-f]{8}$/);
        expect(worldId('   ')).toBe('');
        expect(worldId('🔥')).toMatch(/^world_[0-9a-f]{8}$/);
    });
});
