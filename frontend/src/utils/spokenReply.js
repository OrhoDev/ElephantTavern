import { stripLeadingSpeakerPrefix, stripOuterDialogueQuotes } from './dialogueDisplay';
import { stripOocFromDisplayBlocks } from './ooc';

function voiceForSpeaker(name, { narratorVoice, characterVoice, characterVoices }) {
    const key = String(name || '').trim();
    const map = characterVoices || {};
    const named = key ? String(map[key] || '').trim() : '';
    if (named) return named;
    const low = key.toLowerCase();
    const hit = low
        ? Object.keys(map).find((entry) => entry.toLowerCase() === low)
        : '';
    const folded = hit ? String(map[hit] || '').trim() : '';
    return folded || String(characterVoice || '').trim() || String(narratorVoice || '').trim();
}

function lineText(block) {
    const raw = String(block?.text || '').trim();
    if (block?.kind === 'dialogue') {
        return stripOuterDialogueQuotes(
            stripLeadingSpeakerPrefix(raw, block.speaker, []),
        ).trim();
    }
    if (block?.kind === 'thought') return stripOuterDialogueQuotes(raw).trim();
    return raw;
}

/**
 * Lines to speak, in order. OOC notes, system rows, and speaker names stay out.
 * Narration uses the narrator voice. A spoken line uses that person's voice.
 */
export function spokenSegments(blocks, {
    spans = 'both',
    narratorVoice = '',
    characterVoice = '',
    characterVoices = {},
} = {}) {
    const mode = spans === 'speech' || spans === 'narration' ? spans : 'both';
    const { blocks: kept } = stripOocFromDisplayBlocks(blocks);
    const voices = { narratorVoice, characterVoice, characterVoices };
    const out = [];
    for (const block of kept || []) {
        const kind = String(block?.kind || 'narration');
        if (kind === 'system') continue;
        const text = lineText(block);
        if (!text) continue;
        if (kind === 'dialogue' || kind === 'thought') {
            if (mode === 'narration') continue;
            out.push({
                kind,
                text,
                voice: voiceForSpeaker(block.speaker, voices),
            });
            continue;
        }
        if (mode === 'speech') continue;
        out.push({
            kind,
            text,
            voice: String(narratorVoice || '').trim(),
        });
    }
    return out;
}
