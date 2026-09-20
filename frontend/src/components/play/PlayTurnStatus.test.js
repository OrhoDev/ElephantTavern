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
                    { type: 'attribute', entity: 'Jack Doyle', attribute: 'inventory.sword', new_value: false, committed: true },
                    { type: 'attribute', entity: 'Jack Doyle', attribute: 'location.current', new_value: 'Costco', committed: true },
                    { type: 'combat_state', combat_active: false, committed: true },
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
                    { type: 'milestone', content: 'Kim despises The Clash at Demonhead.', committed: true },
                    { type: 'vitals_delta', entity: 'Jack', impact_severity: 'light', committed: true },
                    { type: 'relation', subject: 'Kim', predicate: 'annoyed_with', object: 'Jack', committed: true },
                ],
            },
        });
        expect(proof.changed).toHaveLength(2);
        expect(proof.changed[0]).toMatch(/Clash at Demonhead/);
        expect(proof.changed[1]).toMatch(/took a light hit/);
    });

    it('keeps location moves in proof data for Logs (input strip hides Changed)', () => {
        const proof = buildPlayTurnProof({
            explicit_location_move: { label: 'Burger joint', previous: "Jack and Kim's apartment" },
        });
        expect(proof.changed).toEqual(['Now at Burger joint.']);
        expect(proof.remembered).toEqual([]);
    });

    it('ignores queued analyst stubs and uncommitted leftovers', () => {
        expect(buildPlayTurnProof({
            analyst_pipeline: { deferred: true, reason: 'queued_background' },
        })).toEqual({ changed: [], remembered: [] });
        const proof = buildPlayTurnProof({
            analyst_pipeline: {
                deferred: true,
                reason: 'queued_background',
                extractions: [
                    { type: 'relation', subject: 'Kim Pine', predicate: 'hostile toward', object: 'Jack Doyle', committed: true },
                    { type: 'attribute', entity: 'Kim Pine', attribute: 'status.mood', new_value: 'irritated', committed: true },
                ],
            },
        });
        expect(proof.changed).toEqual([]);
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

    it('drops recalled snippets that are just the current player line', () => {
        const proof = buildPlayTurnProof({
            memory_retrieval: {
                hit_count: 1,
                hits: [{
                    turn_number: 4,
                    snippet: '[With] [that], [Kim] and [Jack] spend the week',
                }],
            },
        }, { userInput: 'With that, Kim and Jack spend the week in quiet anticipation.' });
        expect(proof.remembered).toEqual([]);
    });

    it('does not invent recall from a hit count with no snippets', () => {
        const proof = buildPlayTurnProof({
            memory_retrieval: { bm25_hits: 3, hit_count: 3, hits: [] },
        });
        expect(proof.remembered).toEqual([]);
    });

    it('does not invent recall from empty session-turn selected rows', () => {
        const proof = buildPlayTurnProof({
            recall: { hit_count: 0, selected: [] },
        });
        expect(proof.remembered).toEqual([]);
    });
});
