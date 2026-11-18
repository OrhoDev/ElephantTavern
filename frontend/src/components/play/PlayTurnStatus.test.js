import { describe, expect, it } from 'vitest';
import { buildPlayTurnProof, playRailHintsFromDiagnostics } from './PlayTurnStatus';
import {
    buildAnalystRevertBody,
    buildTurnStateReceipt,
    resolveTurnStateProof,
} from './turnProofCopy';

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
            'Jack Doyle no longer has the Sword.',
            'Jack Doyle is at Costco.',
        ]);
    });

    it('title-cases emergent inventory slugs in receipt lines', () => {
        const proof = buildPlayTurnProof({
            analyst_pipeline: {
                extractions: [
                    {
                        type: 'attribute',
                        entity: 'Jack Doyle',
                        attribute: 'inventory.peanut_butter_sandwich',
                        new_value: true,
                        committed: true,
                    },
                ],
            },
        });
        expect(proof.changed).toEqual([
            'Jack Doyle now has the Peanut Butter Sandwich.',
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

    it('keeps location moves in proof data (composer receipt reads the same source)', () => {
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

describe('buildTurnStateReceipt', () => {
    const inventoryAndRelation = {
        analyst_pipeline: {
            extractions: [
                { type: 'attribute', entity: 'Jack Doyle', attribute: 'inventory.sword', new_value: true, committed: true },
                { type: 'attribute', entity: 'Jack Doyle', attribute: 'inventory.knife', new_value: false, committed: true },
                { type: 'relation', subject: 'Kim', predicate: 'annoyed_with', object: 'Jack', committed: true },
                { type: 'vitals_delta', entity: 'Jack', impact_severity: 'light', committed: true },
                { type: 'milestone', content: 'Kim despises The Clash at Demonhead.', committed: true },
            ],
        },
        explicit_location_move: { label: 'Burger joint' },
    };

    it('lists every committed change without the composer cap of two', () => {
        const rows = buildTurnStateReceipt(inventoryAndRelation, { canUndo: true });
        expect(rows.map((r) => r.text)).toEqual([
            'Now at Burger joint.',
            'Jack Doyle now has the Sword.',
            'Jack Doyle no longer has the Knife.',
            'Kim annoyed with Jack.',
            'Jack took a light hit.',
            'Kim despises The Clash at Demonhead.',
        ]);
    });

    it('offers Undo only for facts the revert route can clear', () => {
        const rows = buildTurnStateReceipt(inventoryAndRelation, { canUndo: true });
        const byText = Object.fromEntries(rows.map((r) => [r.text, r]));
        expect(byText['Jack Doyle now has the Sword.'].canUndo).toBe(true);
        expect(byText['Jack Doyle now has the Sword.'].revertBody).toEqual({
            entity_name: 'Jack Doyle',
            attribute: 'inventory.sword',
            extract_type: 'attribute',
        });
        expect(byText['Jack Doyle no longer has the Knife.'].canUndo).toBe(false);
        expect(byText['Kim annoyed with Jack.'].canUndo).toBe(true);
        expect(byText['Jack took a light hit.'].canUndo).toBe(false);
        expect(byText['Now at Burger joint.'].canUndo).toBe(false);
    });

    it('hides Undo bodies when canUndo is false', () => {
        const rows = buildTurnStateReceipt(inventoryAndRelation, { canUndo: false });
        expect(rows.every((r) => !r.canUndo && r.revertBody == null)).toBe(true);
    });

    it('stays empty for a queued analyst stub', () => {
        expect(buildTurnStateReceipt({
            analyst_pipeline: {
                deferred: true,
                reason: 'queued_background',
                extractions: [
                    { type: 'attribute', entity: 'Kim', attribute: 'status.mood', new_value: 'irritated', committed: true },
                ],
            },
        }, { canUndo: true })).toEqual([]);
    });

    it('drops Now at when the draft scene no longer matches the place receipt', () => {
        const rows = buildTurnStateReceipt(
            {
                analyst_pipeline: { extractions: [] },
                scene_move: { label: 'Kitchen', previous: 'Apartment' },
            },
            { scene: 'Apartment' },
        );
        expect(rows.map((r) => r.text)).toEqual([]);
        const kept = buildTurnStateReceipt(
            {
                analyst_pipeline: { extractions: [] },
                scene_move: { label: 'Kitchen', previous: 'Apartment' },
            },
            { scene: 'Kitchen' },
        );
        expect(kept.map((r) => r.text)).toEqual(['Now at Kitchen.']);
    });
});

describe('buildAnalystRevertBody', () => {
    it('rejects falsy inventory removals and accepts gains', () => {
        expect(buildAnalystRevertBody({
            type: 'attribute',
            entity: 'Jack',
            attribute: 'inventory.sword',
            new_value: false,
            committed: true,
        })).toBeNull();
        expect(buildAnalystRevertBody({
            type: 'attribute',
            entity: 'Jack',
            attribute: 'inventory.sword',
            new_value: true,
            committed: true,
        })).toEqual({
            entity_name: 'Jack',
            attribute: 'inventory.sword',
            extract_type: 'attribute',
        });
    });
});

describe('resolveTurnStateProof', () => {
    it('prefers live diagnostics then falls back to state_proof', () => {
        const diag = {
            analyst_pipeline: {
                extractions: [
                    { type: 'combat_state', combat_active: true, committed: true },
                ],
            },
        };
        expect(resolveTurnStateProof({ diagnostics: diag, state_proof: { analyst_pipeline: { extractions: [] } } }))
            .toBe(diag);
        expect(resolveTurnStateProof({
            state_proof: {
                analyst_pipeline: {
                    extractions: [
                        { type: 'attribute', entity: 'Kim', attribute: 'status.mood', new_value: 'calm', committed: true },
                    ],
                },
            },
        }).analyst_pipeline.extractions[0].attribute).toBe('status.mood');
    });
});
