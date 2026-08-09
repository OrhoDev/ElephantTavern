import { describe, expect, it } from 'vitest';
import { normalizeTurn, readActiveDraft, withActiveDraftApplied } from './turnDrafts.js';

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

    it('skips error turns without drafts', () => {
        const err = normalizeTurn({ isError: true, text: 'fail' });
        expect(err.drafts).toBeUndefined();
    });
});
