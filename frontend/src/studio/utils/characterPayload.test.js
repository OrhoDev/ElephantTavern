import { describe, expect, it } from 'vitest';
import {
    buildCharacterSaveBody,
    mergeParsedIntoCharForm,
    relationshipTriplesFromJson,
    serializeRelationshipTriples,
} from './characterPayload.js';

it('keeps pronouns through load and save, and an emptied field stays empty', () => {
    const card = { name: 'Pell', pronouns: 'they/them', gender: 'nonbinary' };
    const form = mergeParsedIntoCharForm(card, { _base: card });
    expect(form.pronouns).toBe('they/them');
    expect(buildCharacterSaveBody(form)).toMatchObject({ pronouns: 'they/them', gender: 'nonbinary' });
    expect(buildCharacterSaveBody({ ...form, pronouns: '' }).pronouns).toBe('');
    expect(buildCharacterSaveBody({ name: 'Pell', _base: card }).pronouns).toBe('they/them');
});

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

    it('keeps a cleared sheet field as an empty string', () => {
        const body = buildCharacterSaveBody({
            name: 'Ren',
            appearance: '',
            personality: '',
            speech_style: '',
            background: '',
            first_message: '',
            mes_example: '',
            relationship_triples: [],
            secrets: [{ _clientId: 'secret-3', id: '', body: 'Keeps a spare key.' }],
            _base: {
                appearance: 'Old coat',
                personality: 'Old',
                psychology_and_rp: 'Also old',
                speech_style: 'Old voice',
                background: 'Old life',
                scenario: 'Old opening',
                portrait: '/portraits/ren.png',
                state: { relationships: { Mira: 'wary' } },
            },
        });
        expect(body.appearance).toBe('');
        expect(body.personality).toBe('');
        expect(body.speech_style).toBe('');
        expect(body.background).toBe('');
        expect(body.first_message).toBe('');
        expect(body.example_dialogue).toBe('');
        expect(body.scenario).toBe('');
        expect(body.starting_scenarios).toEqual([]);
        expect(body.psychology_and_rp).toBeUndefined();
        expect(body.portrait).toBe('/portraits/ren.png');
        expect(body.state.relationships).toEqual({});
        expect(body.secrets).toEqual([
            { id: 'secret-3', body: 'Keeps a spare key.', audiences: [] },
        ]);
    });

    it('does not copy appearance into a missing background', () => {
        const form = mergeParsedIntoCharForm({ name: 'Ren', appearance: 'A coat' }, {});
        expect(form.appearance).toBe('A coat');
        expect(form.background).toBe('');
    });
});
