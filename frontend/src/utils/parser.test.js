import { describe, expect, it } from 'vitest';
import { parseNarration } from './parser';
import { plainToPanels } from './turnEditing';
import {
    isMechanicalCommandPanel,
    narrationNeedsClientParse,
    parsedNarrationToPlayBlocks,
    turnPanelsToMangaRawPanels,
} from './narrationBlocks';

describe('shared turn projection', () => {
    it('hides ghost mechanical lines in both layouts', () => {
        expect(isMechanicalCommandPanel({ type: 'system', text: 'Kesh took 12 damage.' })).toBe(true);
        expect(isMechanicalCommandPanel({ type: 'system', text: 'The gate creaks open.' })).toBe(false);
        const raw = turnPanelsToMangaRawPanels({
            panels: [
                { type: 'narration', text: 'Rain on the plaza.' },
                { type: 'system', text: 'Kesh took 12 damage.' },
                { type: 'system', text: 'The gate creaks open.' },
            ],
        });
        expect(raw.map((p) => p.text)).toEqual(['Rain on the plaza.', 'The gate creaks open.']);
    });

    it('keeps world_update on the no-panels fallback path', () => {
        const raw = turnPanelsToMangaRawPanels({ narration: 'Rain falls.', world_update: 'Curfew begins.' });
        expect(raw).toEqual([
            { type: 'explanation', text: 'Rain falls.' },
            { type: 'world_update', text: 'Curfew begins.' },
        ]);
    });
});

describe('narrationNeedsClientParse', () => {
    it('skips plain prose', () => {
        expect(narrationNeedsClientParse('Jordan dives low. Kesh steps forward.')).toBe(false);
    });

    it('detects quoted dialogue', () => {
        expect(narrationNeedsClientParse('Kesh shouts, "Sector four!"')).toBe(true);
    });
});

describe('parsedNarrationToPlayBlocks', () => {
    it('returns a single narration block for plain prose', () => {
        const blocks = parsedNarrationToPlayBlocks('The rain falls on the plaza.');
        expect(blocks).toEqual([{ kind: 'narration', text: 'The rain falls on the plaza.' }]);
    });
});

describe('parseNarration', () => {
    it('splits mixed prose into narration and dialogue with speaker attribution', () => {
        const raw =
            'Jordan dives low. Kesh shouts, "Sector four, more sashes!" Ren yelps.';
        const panels = parseNarration(raw, {
            characters: [{ name: 'Kesh' }, { name: 'Jordan Reed' }],
        });
        const dialogue = panels.filter((p) => p.type === 'dialogue');
        expect(dialogue.length).toBe(1);
        expect(dialogue[0].text).toBe('Sector four, more sashes!');
        expect(dialogue[0].speaker).toBe('Kesh');
        expect(panels.some((p) => p.type === 'explanation')).toBe(true);
    });

    it('does not attribute NPC dialogue to the player character', () => {
        const raw =
            'A gray-sashed officer eyes Jordan Reed with suspicion. "Can I help you, traveler?" they ask.';
        const panels = parseNarration(raw, {
            characters: [{ name: 'Jordan Reed' }],
            userCharacterName: 'Jordan Reed',
        });
        const dialogue = panels.filter((p) => p.type === 'dialogue');
        expect(dialogue.length).toBe(1);
        expect(dialogue[0].speaker).toBeFalsy();
    });

    it('attributes dialogue after a standalone first-name speaker label', () => {
        const raw = 'Kim:\n"Do me a favor and keep the engine running."';
        const panels = parseNarration(raw, {
            characters: [{ name: 'Kim Pine' }],
        });
        const dialogue = panels.filter((p) => p.type === 'dialogue');
        expect(dialogue.length).toBe(1);
        expect(dialogue[0].speaker).toBe('Kim Pine');
        expect(panels.some((p) => p.type === 'explanation' && /^Kim:/.test(p.text))).toBe(false);
    });

    it('attributes Julie when she says follows a Julie paragraph on the same line', () => {
        const raw =
            'Julie Powers stands in the doorway, glaring at the pair. "You think you\'re so special?" she says.';
        const panels = parseNarration(raw, {
            characters: [{ name: 'Julie Powers' }, { name: 'Kim Pine' }],
        });
        const dialogue = panels.filter((p) => p.type === 'dialogue');
        expect(dialogue[0].speaker).toBe('Julie Powers');
    });

    it('attributes solo quote on next line after single-speaker narration', () => {
        const raw =
            'Julie Powers stands in the doorway, glaring at Jack and Kim.\n"You think you\'re so special?"\nshe says loudly.';
        const panels = parseNarration(raw, {
            characters: [{ name: 'Julie Powers' }, { name: 'Kim Pine' }, { name: 'Jack Doyle' }],
            userCharacterName: 'Jack Doyle',
        });
        const dialogue = panels.filter((p) => p.type === 'dialogue');
        expect(dialogue[0].speaker).toBe('Julie Powers');
    });
});

describe('plainToPanels', () => {
    it('uses the roster-aware parser instead of minting unknown speakers', () => {
        const raw = 'Kesh: "Keep him upright."';
        const panels = plainToPanels(raw, {
            characters: [{ name: 'Guild Officer Kesh' }, { name: 'Jordan Reed' }],
        });
        const dialogue = panels.filter((p) => p.type === 'dialogue');
        expect(dialogue.length).toBe(1);
        expect(dialogue[0].speaker).toBe('Guild Officer Kesh');
        expect(dialogue[0].text).toBe('Keep him upright.');
    });
});
