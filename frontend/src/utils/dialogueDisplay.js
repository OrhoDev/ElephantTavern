import { findCharacterByName } from '../components/CharacterHoverTip';
import { sanitizeSpeakerName } from './speakerNames';

/** One stable key per cast member (handles "Kesh" vs "Guild Officer Kesh"). */
export function resolveSpeakerKey(speaker, characters = []) {
    const raw = String(speaker || '').trim();
    if (!raw) return '';

    const ch = findCharacterByName(characters, raw);
    if (ch?.name) return String(ch.name).trim().toLowerCase();

    const low = raw.toLowerCase();
    let best = '';
    for (const c of characters || []) {
        const nm = String(c?.name || '').trim();
        if (!nm) continue;
        const nl = nm.toLowerCase();
        if (low === nl || low.includes(nl) || nl.includes(low)) {
            if (nm.length > best.length) best = nl;
        }
    }
    if (best) return best;

    const clean = sanitizeSpeakerName(raw, characters);
    return clean ? clean.toLowerCase() : '';
}

export function canonicalSpeakerName(speaker, characters = []) {
    const raw = String(speaker || '').trim();
    if (!raw) return '';
    const ch = findCharacterByName(characters, raw);
    if (ch?.name) return String(ch.name).trim();
    return sanitizeSpeakerName(raw, characters) || raw;
}

/**
 * Hide repeat dialogue strip headers when the same character speaks again
 * with only narration between — keeps all text, removes duplicate chrome.
 * In 1:1 scenes (soleNpcName), hide all NPC dialogue headers — the cast is obvious.
 */
export function annotateDialogueHeaders(blocks, characters = [], { soleNpcName = '' } = {}) {
    const soleKey = soleNpcName
        ? resolveSpeakerKey(soleNpcName, characters) || String(soleNpcName).trim().toLowerCase()
        : '';
    let lastDialogueKey = '';
    return (blocks || []).map((b) => {
        if (b.kind !== 'dialogue') return b;
        const key = resolveSpeakerKey(b.speaker, characters);
        const hideForOneToOne = Boolean(soleKey && key && key === soleKey);
        const hideDialogueHeader = hideForOneToOne || Boolean(key && key === lastDialogueKey);
        if (key) lastDialogueKey = key;
        const speaker = canonicalSpeakerName(b.speaker, characters) || b.speaker;
        return { ...b, speaker, hideDialogueHeader };
    });
}
