import { describe, expect, it } from 'vitest';
import { extractStreamingNarration, settleArrivingText, stripStreamingLedger } from './streamNarration';

describe('stripStreamingLedger', () => {
    it('cuts a finished and a still-arriving ledger block', () => {
        expect(stripStreamingLedger('She nods.\n<ledger>\nnone\n</ledger>').trim()).toBe('She nods.');
        expect(stripStreamingLedger('She nods.\n<ledger>\nitem Ren "comp').trim()).toBe('She nods.');
        expect(stripStreamingLedger('She nods.\n<ledg').trim()).toBe('She nods.');
        expect(stripStreamingLedger('She nods.\n<').trim()).toBe('She nods.');
    });

    it('leaves prose and speaker tags alone', () => {
        const spoken = '<Mira>Keep the ledger shut.</Mira>';
        expect(stripStreamingLedger(spoken)).toBe(spoken);
        expect(extractStreamingNarration('<narration>Rain.<ledger>')).toBe('Rain.');
    });
});

describe('settleArrivingText', () => {
    it('never shows part of a tag or a note for the engine', () => {
        const reply = '<scene_update>Ember Market</scene_update>\n<present>Ren Carver</present>\n\nFog.\n\n<Ren Carver>Come on.</Ren Carver>\n\nThey walk.\n<ledger>\nfact "Ren" job "smith"\n</ledger>';
        for (let i = 1; i <= reply.length; i += 1) {
            const shown = settleArrivingText(reply.slice(0, i)).replace(/<Ren Carver>[^<]*<\/>/g, '');
            expect(shown).not.toMatch(/[<>]|scene|present|Market|ledger|fact/);
        }
        expect(settleArrivingText(reply).trim()).toBe('Fog.\n\n<Ren Carver>Come on.</>\n\nThey walk.');
    });

    it('shows speech as speech while it is being written', () => {
        expect(settleArrivingText('Fog.\n<Ren Carver>Come o')).toBe('Fog.\n<Ren Carver>Come o</>');
        expect(settleArrivingText('<Ren Carver>Come on.</Ren Ca')).toBe('<Ren Carver>Come on.</>');
        expect(settleArrivingText('<Ren>Come on.\n\nThey walk.')).toBe('<Ren>Come on.</>\n\nThey walk.');
        expect(settleArrivingText('<Ren>Hey. <Mira>What?</Ren>')).toBe('<Ren>Hey. </><Mira>What?</>');
    });

    it('holds back thinking and a reply that is no story text', () => {
        expect(settleArrivingText('<think>The player wants')).toBe('');
        expect(settleArrivingText('<think>Short.</think>Rain falls.')).toBe('Rain falls.');
        expect(settleArrivingText('{"narration": "Rain')).toBe('');
    });

    it('leaves a lone angle bracket in the story', () => {
        expect(settleArrivingText('She chalks 2 < 3 on the wall.\nThen')).toBe('She chalks 2 < 3 on the wall.\nThen');
    });
});
