import { describe, expect, it } from 'vitest';
import { worldImportNotice } from './_worldImport';

describe('worldImportNotice', () => {
    it('says only that the world is here when nothing clashed', () => {
        expect(worldImportNotice({ world_id: 'mill', world_copies: [], kept: { items: [] } }))
            .toBe('Imported world "mill".');
    });

    it('names the entries that were already here', () => {
        const text = worldImportNotice({ world_id: 'mill', world_copies: ['mira'], kept: { techniques: ['flame'], items: [] } });
        expect(text).toContain('mira. Yours is unchanged');
        expect(text).toContain('Kept your own version of flame');
    });
});
