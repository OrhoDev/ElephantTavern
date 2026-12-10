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

    it('round-trips import review fields the editor loaded', () => {
        const body = buildCharacterSaveBody({
            name: 'Ren',
            import_source: 'sillytavern',
            import_notes: 'Check the first message.',
            import_warnings: ['empty personality'],
            import_empty_fields: ['scenario'],
            import_review_recommended: true,
        });
        expect(body.import_source).toBe('sillytavern');
        expect(body.import_notes).toBe('Check the first message.');
        expect(body.import_warnings).toEqual(['empty personality']);
        expect(body.import_empty_fields).toEqual(['scenario']);
        expect(body.import_review_recommended).toBe(true);
    });

    it('keeps a dismissed import review dismissed', () => {
        const body = buildCharacterSaveBody({
            name: 'Ren',
            import_review_recommended: false,
            import_warnings: [],
            _base: {
                import_review_recommended: true,
                import_warnings: ['stale'],
                import_source: 'sillytavern',
            },
        });
        expect(body.import_review_recommended).toBe(false);
        expect(body.import_warnings).toEqual([]);
        expect(body.import_source).toBe('sillytavern');
    });
});
