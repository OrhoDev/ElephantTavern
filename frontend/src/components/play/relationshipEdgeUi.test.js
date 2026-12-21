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
        expect(parseRelationshipLabel('Ex-boyfriend/Stallmate (Aggressive annoyance)')).toEqual({
            role: 'Ex-boyfriend / Stallmate',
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
            name: 'Ren Carver',
            state: {
                relationships: {
                    'Mira Ashford': 'Ex-boyfriend/Stallmate (Aggressive annoyance)',
                    'Toll Clerk': 'Stallmate (Sardonic solidarity)',
                },
            },
        });
        expect(rows).toHaveLength(2);
        expect(rows[0].target).toBe('Mira Ashford');
        expect(rows[0].role).toBe('Ex-boyfriend / Stallmate');
        expect(rows[0].stance).toBe('Aggressive annoyance');
    });
});

describe('parseRelationshipEdges', () => {
    it('keeps only character relationship edges', () => {
        const rows = parseRelationshipEdges({
            nodes: [
                { id: 'char:jordan_reed', label: 'Jordan Reed' },
                { id: 'char:guild_officer_kesh', label: 'Guild Officer Kesh' },
            ],
            edges: [
                { source: 'char:jordan_reed', target: 'scene:current', label: 'present' },
                { source: 'char:jordan_reed', target: 'char:guild_officer_kesh', label: 'Cautious' },
            ],
        });
        expect(rows).toEqual([
            { from: 'Jordan Reed', to: 'Guild Officer Kesh', label: 'Cautious' },
        ]);
    });
});

describe('incomingViewsForSubject', () => {
    it('indexes other characters views toward the subject', () => {
        const rows = [
            { from: 'Mira Ashford', to: 'Ren Carver', label: "Friend (She's chronically grumpy)" },
        ];
        const map = incomingViewsForSubject(rows, 'Ren Carver');
        expect(map.get('mira ashford')).toEqual({
            from: 'Mira Ashford',
            role: 'Friend',
            stance: "She's chronically grumpy",
        });
    });
});

describe('formatRoleLabel', () => {
    it('normalizes slash-separated roles', () => {
        expect(formatRoleLabel('Ex-boyfriend/Stallmate')).toBe('Ex-boyfriend / Stallmate');
    });
});
