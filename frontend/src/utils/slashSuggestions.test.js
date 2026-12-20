import { describe, expect, it } from 'vitest';
import {
    buildParameterSuggestions,
    getSlashArgContext,
    replaceSlashArg,
    tokenizeSlashRest,
    turnFeedbackSuggestions,
} from './slashSuggestions';

describe('tokenizeSlashRest', () => {
    it('keeps quoted multi-word names', () => {
        expect(tokenizeSlashRest(' "Ren Carver" sword')).toEqual(['Ren Carver', 'sword']);
    });
});

describe('getSlashArgContext', () => {
    it('keeps bare / and partial commands on the command token', () => {
        expect(getSlashArgContext('/').editingIndex).toBe(-1);
        expect(getSlashArgContext('/spa').editingIndex).toBe(-1);
        expect(getSlashArgContext('/spa').command).toBe('/spa');
    });

    it('treats trailing space as the next empty arg', () => {
        const ctx = getSlashArgContext('/condition stunned ');
        expect(ctx.command).toBe('/condition');
        expect(ctx.tokens).toEqual(['stunned']);
        expect(ctx.editingIndex).toBe(1);
        expect(ctx.filter).toBe('');
    });

    it('edits the last incomplete token', () => {
        const ctx = getSlashArgContext('/dead Ki');
        expect(ctx.editingIndex).toBe(0);
        expect(ctx.filter).toBe('Ki');
    });
});

describe('replaceSlashArg', () => {
    it('quotes multi-word values', () => {
        expect(replaceSlashArg('/spawn ', 0, 'Ren Carver', { trailSpace: false })).toBe(
            '/spawn "Ren Carver"',
        );
    });
});

describe('turnFeedbackSuggestions', () => {
    it('lists recent narrated turns newest first', () => {
        const rows = turnFeedbackSuggestions([
            { turn: 1, narration_text: 'First beat.' },
            { turn: 2, narration_text: 'Second beat with more text for clipping.' },
            { turn: 3, narration_text: '' },
        ]);
        expect(rows.map((r) => r.value)).toEqual(['2', '1']);
        expect(rows[0].tag).toBe('Turn');
        expect(rows[0].label.startsWith('2 —')).toBe(true);
    });
});

describe('buildParameterSuggestions', () => {
    it('suggests characters for /spawn with prefix match even if already in scene', () => {
        const { suggestions } = buildParameterSuggestions('/spawn C', {
            roster: ['Ren Carver', 'Mira Ashford', 'Young Courier'],
            characters: [{ name: 'Ren Carver' }],
        });
        expect(suggestions.map((s) => s.value)).toEqual(['Ren Carver', 'Young Courier']);
        expect(suggestions.find((s) => s.value === 'Ren Carver')?.tag).toBe('In scene');
        expect(suggestions.find((s) => s.value === 'Young Courier')?.tag).toBe('Character');
    });

    it('does not offer mood labels for /mood', () => {
        const people = [{ name: 'Ren Carver' }, { name: 'Guild Officer Kesh' }];
        const mood = buildParameterSuggestions('/mood "Ren Carver" fur', { characters: people });
        expect(mood.suggestions.map((s) => s.value)).not.toContain('furious');
    });

    it('suggests characters for /dead with prefix match (Minecraft-style)', () => {
        const { suggestions } = buildParameterSuggestions('/dead C', {
            characters: [
                { name: 'Ren Carver' },
                { name: 'Mira Ashford' },
                { name: 'Young Courier' },
            ],
        });
        expect(suggestions.map((s) => s.value)).toEqual(['Ren Carver', 'Young Courier']);
    });

    it('does not substring-match mid-name for args', () => {
        const { suggestions } = buildParameterSuggestions('/spawn in', {
            roster: ['Ren Carver', 'Mira Ashford'],
            characters: [],
        });
        // "Pilgrim" contains "in" but must not match; only prefix
        expect(suggestions.map((s) => s.value)).toEqual([]);
    });

    it('suggests turn numbers and flags for /good', () => {
        const { suggestions } = buildParameterSuggestions('/good ', {
            turns: [{ turn: 7, narration_text: 'Ren stops mid-roll.' }],
        });
        const values = suggestions.map((s) => s.value);
        expect(values).toContain('world');
        expect(values).toContain('refresh');
        expect(values).toContain('7');
    });

    it('suggests lock targets', () => {
        const { suggestions } = buildParameterSuggestions('/lock ', {});
        expect(suggestions.map((s) => s.value)).toEqual(['time', 'location']);
    });

    it('suggests techniques for /use', () => {
        const { suggestions } = buildParameterSuggestions('/use pu', {
            characters: [{ name: 'Jordan', base_techniques: ['Punch', 'Kick'] }],
            userChar: 'Jordan',
        });
        expect(suggestions.map((s) => s.value)).toEqual(['Punch']);
    });
});
