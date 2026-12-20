import { describe, expect, it } from 'vitest';
import {
    parseActiveEntityCards,
    parseMarkdownFields,
    parseReferencedEntityLines,
} from './pulledContextParse';

describe('parseActiveEntityCards', () => {
    it('groups lines under ## character headers', () => {
        const block = `<active_entities>
## Jordan Reed
**Vitals:** WP 100/100
**Appearance:** Towering build

## Ren Carver
**Vitals:** WP 80/80
</active_entities>`;
        const cards = parseActiveEntityCards(block);
        expect(cards).toHaveLength(2);
        expect(cards[0].title).toBe('Jordan Reed');
        expect(cards[0].fields).toHaveLength(2);
        expect(cards[0].fields[0].label).toBe('Vitals');
        expect(cards[1].title).toBe('Ren Carver');
    });

    it('ignores nested scene_social_map', () => {
        const block = `<active_entities>
## Mira Ashford
**Inventory:** none
<scene_social_map>
foo
</scene_social_map>
</active_entities>`;
        const cards = parseActiveEntityCards(block);
        expect(cards).toHaveLength(1);
        expect(cards[0].body).not.toContain('scene_social_map');
    });

    it('does not strip a nested close tag when the outer wrapper is missing', () => {
        const block = `## Mira Ashford
**Inventory:** none
<scene_social_map>
foo
</scene_social_map>`;
        const cards = parseActiveEntityCards(block);
        expect(cards).toHaveLength(1);
        expect(cards[0].body).not.toContain('scene_social_map');
    });
});

describe('parseMarkdownFields', () => {
    it('parses bold labels', () => {
        const fields = parseMarkdownFields(['**Speech Style:** Terse', 'plain line']);
        expect(fields[0]).toEqual({ label: 'Speech Style', value: 'Terse' });
        expect(fields[1]).toEqual({ label: '', value: 'plain line' });
    });
});

describe('parseReferencedEntityLines', () => {
    it('parses [kind] prefixed reference lines', () => {
        const lines = parseReferencedEntityLines(
            '[character] Sera Voss - Delivery girl\n[location] The Wall - venue',
        );
        expect(lines).toHaveLength(2);
        expect(lines[0].kind).toBe('character');
        expect(lines[0].title).toBe('Sera Voss');
    });
});
