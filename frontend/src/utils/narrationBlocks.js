import { parseNarration, sanitizeSpeakerName } from './parser';

/** True when client-side mixed-prose parsing can change structure beyond plain narration. */
export function narrationNeedsClientParse(raw) {
    const src = String(raw || '').trim();
    if (!src) return false;
    if (/["\u201c\u00ab]/.test(src)) return true;
    if (/\*\*[^*]+\*\*|\*[^*\n]+\*/.test(src)) return true;
    if (/(?:^|\n)\s*[A-Za-z][A-Za-zÀ-ÿ\s'-]{1,40}:\s*["\u201c*']/m.test(src)) return true;
    if (/(?:^|\n)\s*[[\u2699]/m.test(src)) return true;
    return false;
}

/** Map parser panel types to RegularTurn block kinds. */
export function panelToPlayBlock(panel, characters = []) {
    if (!panel || !panel.type) return null;
    const text = String(panel.text || '').trim();
    if (!text && panel.type !== 'dialogue') return null;

    if (panel.type === 'dialogue') {
        const speaker = sanitizeSpeakerName(panel.speaker, characters);
        return {
            kind: 'dialogue',
            speaker,
            text,
            framed: true,
        };
    }
    if (panel.type === 'thought') {
        const speaker = panel.speaker
            ? sanitizeSpeakerName(panel.speaker, characters) || null
            : null;
        return {
            kind: 'thought',
            speaker,
            text,
        };
    }
    if (panel.type === 'impact' || panel.type === 'exclamation') {
        return { kind: 'impact', text };
    }
    if (panel.type === 'status' || panel.type === 'sys_event') {
        return { kind: 'system', text };
    }
    // explanation + default narration prose
    return { kind: 'narration', text };
}

/** Split mixed narrator prose into play blocks (dialogue strips + narration). */
export function parsedNarrationToPlayBlocks(raw, { characters = [], userCharacterName = '' } = {}) {
    const src = String(raw || '').trim();
    if (!src) return [];
    if (!narrationNeedsClientParse(src)) {
        return [{ kind: 'narration', text: src }];
    }
    return parseNarration(src, { characters, userCharacterName })
        .map((p) => panelToPlayBlock(p, characters))
        .filter(Boolean);
}
