import { describe, expect, it } from 'vitest';
import {
    formatRoleLabel,
    incomingViewsForSubject,
    parseRelationshipEdges,
    parseRelationshipLabel,
    relationshipsFromCharacter,
} from './relationshipEdgeUi';

describe('parseRelationshipLabel', () => {
    it('splits role and stance from parenthetical form', () => {
        expect(parseRelationshipLabel('Ex-boyfriend/Bandmate (Aggressive annoyance)')).toEqual({
            role: 'Ex-boyfriend / Bandmate',
            stance: 'Aggressive annoyance',
        });
    });

    it('treats bare strings as stance-only', () => {
        expect(parseRelationshipLabel('Cautious')).toEqual({
            role: '',
            stance: 'Cautious',
        });
    });
});

describe('relationshipsFromCharacter', () => {
    it('maps character relationships to target rows', () => {
        const rows = relationshipsFromCharacter({
            name: 'Kim Pine',
            state: {
                relationships: {
                    'Scott Pilgrim': 'Ex-boyfriend/Bandmate (Aggressive annoyance)',
                    'Stephen Stills': 'Bandmate (Sardonic solidarity)',
                },
            },
        });
        expect(rows).toHaveLength(2);
        expect(rows[0].target).toBe('Scott Pilgrim');
        expect(rows[0].role).toBe('Ex-boyfriend / Bandmate');
        expect(rows[0].stance).toBe('Aggressive annoyance');
    });
});

describe('parseRelationshipEdges', () => {
    it('keeps only character relationship edges', () => {
        const rows = parseRelationshipEdges({
            nodes: [
                { id: 'char:jack_doyle', label: 'Jack Doyle' },
                { id: 'char:maki_zenin', label: 'Maki Zenin' },
            ],
            edges: [
                { source: 'char:jack_doyle', target: 'scene:current', label: 'present' },
                { source: 'char:jack_doyle', target: 'char:maki_zenin', label: 'Cautious' },
            ],
        });
        expect(rows).toEqual([
            { from: 'Jack Doyle', to: 'Maki Zenin', label: 'Cautious' },
        ]);
    });
});

describe('incomingViewsForSubject', () => {
    it('indexes other characters views toward the subject', () => {
        const rows = [
            { from: 'Scott Pilgrim', to: 'Kim Pine', label: "Friend (She's chronically grumpy)" },
        ];
        const map = incomingViewsForSubject(rows, 'Kim Pine');
        expect(map.get('scott pilgrim')).toEqual({
            from: 'Scott Pilgrim',
            role: 'Friend',
            stance: "She's chronically grumpy",
        });
    });
});

describe('formatRoleLabel', () => {
    it('normalizes slash-separated roles', () => {
        expect(formatRoleLabel('Ex-boyfriend/Bandmate')).toBe('Ex-boyfriend / Bandmate');
    });
});
