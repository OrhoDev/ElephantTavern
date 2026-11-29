import { describe, expect, it } from 'vitest';
import {
    buildCharacterSaveBody,
    relationshipTriplesFromJson,
    serializeRelationshipTriples,
} from './characterPayload.js';

describe('relationship strength', () => {
    it('keeps a trusts strength through load and save', () => {
        const loaded = relationshipTriplesFromJson({
            relationship_triples: [
                {
                    predicate: 'trusts',
                    object: '{{user}}',
                    context: 'Wary. Keeps distance.',
                    strength: 0.25,
                },
            ],
        });
        expect(loaded[0].strength).toBe(0.25);
        const saved = serializeRelationshipTriples(loaded);
        expect(saved[0]).toEqual({
            object: '{{user}}',
            predicate: 'trusts',
            context: 'Wary. Keeps distance.',
            strength: 0.25,
        });
        const body = buildCharacterSaveBody({
            name: 'Ren',
            relationship_triples: loaded,
        });
        expect(body.relationship_triples[0].strength).toBe(0.25);
    });
});
