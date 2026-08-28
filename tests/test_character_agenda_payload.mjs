/**
 * Character agenda payload round-trip (Goals upgrade in place).
 * Run: node --test tests/test_character_agenda_payload.mjs
 */

import assert from 'node:assert/strict';
import test from 'node:test';
import {
    agendasFromJson,
    deriveGoalsFromAgendas,
    serializeAgendas,
} from '../frontend/src/studio/utils/agendaPayload.js';

test('legacy goals hydrate into structured agendas', () => {
    const rows = agendasFromJson({ goals: ['Pay the toll', 'Find Ren'] });
    assert.equal(rows.length, 2);
    assert.equal(rows[0].goal, 'Pay the toll');
    assert.equal(rows[0].priority, 3);
});

test('serialize emits structured agendas and derived goals', () => {
    const serialized = serializeAgendas([
        { goal: 'Pay the toll', priority: 4, blocking_condition: 'needs papers' },
    ]);
    assert.deepEqual(serialized, [
        { goal: 'Pay the toll', priority: 4, blocking_condition: 'needs papers' },
    ]);
    assert.deepEqual(deriveGoalsFromAgendas(serialized), ['Pay the toll']);
});

test('deriveGoalsFromAgendas drops empty rows', () => {
    const goals = deriveGoalsFromAgendas([
        { goal: 'Keep watch', priority: 2, blocking_condition: '' },
        { goal: '   ', priority: 3, blocking_condition: '' },
    ]);
    assert.deepEqual(goals, ['Keep watch']);
});
