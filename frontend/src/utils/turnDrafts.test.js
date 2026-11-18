import { describe, expect, it } from 'vitest';
import { nextDraftAction, normalizeTurn, readActiveDraft, withActiveDraftApplied } from './turnDrafts.js';

describe('turnDrafts', () => {
    it('promotes panels into drafts', () => {
        const t = normalizeTurn({ panels: [{ type: 'narration', text: 'Hi' }], scene: 'Gate' });
        expect(t.drafts).toHaveLength(1);
        expect(t.active_draft_index).toBe(0);
        expect(t.panels[0].text).toBe('Hi');
        expect(t.scene).toBe('Gate');
    });

    it('readActiveDraft respects index bounds', () => {
        const turn = {
            drafts: [{ scene: 'A' }, { scene: 'B' }],
            active_draft_index: 9,
        };
        const active = readActiveDraft(turn);
        expect(active.idx).toBe(1);
        expect(active.draft.scene).toBe('B');
    });

    it('withActiveDraftApplied overlays draft fields', () => {
        const out = withActiveDraftApplied(
            { drafts: [{ scene: 'Market' }], panels: [], scene: 'Gate' },
            0,
        );
        expect(out.scene).toBe('Market');
    });

    it('withActiveDraftApplied drops a sibling draft place receipt', () => {
        const out = withActiveDraftApplied(
            {
                drafts: [
                    {
                        scene: 'Kitchen',
                        diagnostics: { scene_move: { label: 'Kitchen' } },
                        state_proof: { scene_move: { label: 'Kitchen' } },
                    },
                    { scene: 'Apartment', panels: [] },
                ],
                scene: 'Kitchen',
                diagnostics: { scene_move: { label: 'Kitchen' } },
                state_proof: { scene_move: { label: 'Kitchen' } },
                active_draft_index: 0,
            },
            1,
        );
        expect(out.scene).toBe('Apartment');
        expect(out.diagnostics).toBeUndefined();
        expect(out.state_proof).toBeUndefined();
    });

    it('skips error turns without drafts', () => {
        const err = normalizeTurn({ isError: true, text: 'fail' });
        expect(err.drafts).toBeUndefined();
    });

    it('right arrow generates on the last take and cycles earlier takes', () => {
        expect(nextDraftAction(0, 1)).toBe('generate');
        expect(nextDraftAction(1, 2)).toBe('generate');
        expect(nextDraftAction(0, 2)).toBe('select');
        expect(nextDraftAction(0, 0)).toBe('none');
    });
});
