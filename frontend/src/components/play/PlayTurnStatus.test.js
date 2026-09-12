import { describe, expect, it } from 'vitest';
import { buildPlayTurnProof, playRailHintsFromDiagnostics } from './PlayTurnStatus';

describe('playRailHintsFromDiagnostics', () => {
    it('highlights diagnostics when turn diagnostics exist', () => {
        expect(playRailHintsFromDiagnostics({ turn_rail: [], llm_routes: [] })).toEqual({
            diagnostics: true,
            cast: false,
        });
    });

    it('highlights cast when occupancy reports an arrival', () => {
        expect(playRailHintsFromDiagnostics({
            turn_rail: [{ id: 'occupancy', ran: true, reason: 'arrived', detail: 'Kim Pine' }],
        })).toEqual({
            diagnostics: true,
            cast: true,
        });
    });
});

describe('buildPlayTurnProof', () => {
    it('is empty when nothing happened', () => {
        expect(buildPlayTurnProof({})).toEqual({ changed: [], remembered: [] });
        expect(buildPlayTurnProof({
            llm_routes: [{ stage: 'narrator', provider: 'groq', model: 'llama-3.3-70b-versatile' }],
        })).toEqual({ changed: [], remembered: [] });
    });

    it('does not put narrator model on the strip', () => {
        const proof = buildPlayTurnProof({
            llm_routes: [
                { stage: 'narrator', provider: 'openai', model: 'gpt-4o', fallback_used: true },
            ],
        });
        expect(proof.changed).toEqual([]);
        expect(proof.remembered).toEqual([]);
    });

    it('humanizes inventory and location extractions', () => {
        const proof = buildPlayTurnProof({
            analyst_pipeline: {
                extractions: [
                    { type: 'attribute', entity: 'Jack Doyle', attribute: 'inventory.sword', new_value: false },
                    { type: 'attribute', entity: 'Jack Doyle', attribute: 'location.current', new_value: 'Costco' },
                    { type: 'combat_state', combat_active: false },
                ],
            },
        });
        expect(proof.changed).toEqual([
            'Jack Doyle no longer has the sword.',
            'Jack Doyle is at Costco.',
        ]);
    });

    it('caps changed lines at two', () => {
        const proof = buildPlayTurnProof({
            analyst_pipeline: {
                extractions: [
                    { type: 'milestone', content: 'Kim despises The Clash at Demonhead.' },
                    { type: 'vitals_delta', entity: 'Jack', impact_severity: 'light' },
                    { type: 'relation', subject: 'Kim', predicate: 'annoyed_with', object: 'Jack' },
                ],
            },
        });
        expect(proof.changed).toHaveLength(2);
        expect(proof.changed[0]).toMatch(/Clash at Demonhead/);
        expect(proof.changed[1]).toMatch(/took a light hit/);
    });

    it('remembers a retrieval snippet with turn number', () => {
        const proof = buildPlayTurnProof({
            memory_retrieval: {
                bm25_hits: 1,
                hit_count: 1,
                hits: [{ turn_number: 14, snippet: "Kim Pine despises the band 'The Clash at Demonhead'." }],
            },
        });
        expect(proof.remembered).toEqual([
            "From earlier (turn 14): Kim Pine despises the band 'The Clash at Demonhead'.",
        ]);
    });

    it('falls back to a count when hits have no snippets', () => {
        const proof = buildPlayTurnProof({
            memory_retrieval: { bm25_hits: 3, hit_count: 3, hits: [] },
        });
        expect(proof.remembered).toEqual(['Brought back 3 earlier moments from this chat.']);
    });
});
