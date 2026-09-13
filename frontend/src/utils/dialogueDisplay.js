import { findCharacterByName } from '../components/CharacterHoverTip';
import { parsedNarrationToPlayBlocks } from './narrationBlocks';
import { parseSpeakerPrefix, sanitizeSpeakerName } from './speakerNames';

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
 * In 1:1 character-DM scenes (soleNpcName), hide all NPC dialogue headers — the cast is obvious.
 */
/** Split narration blocks that still embed `Name: "…"` mixed prose. */
export function expandMixedNarrationBlocks(blocks, { characters = [], userCharacterName = '' } = {}) {
    const out = [];
    for (const b of blocks || []) {
        if (b.kind === 'narration') {
            const sub = parsedNarrationToPlayBlocks(b.text || '', { characters, userCharacterName });
            const mixed = sub.length > 1 || sub.some((x) => x.kind !== 'narration');
            if (mixed) {
                out.push(...sub);
                continue;
            }
        }
        out.push(b);
    }
    return out;
}

/** Remove a redundant `Kim:` / `Kim Pine:` prefix from dialogue body text. */
export function stripLeadingSpeakerPrefix(text, speaker, characters = []) {
    const raw = String(text || '');
    if (!raw.trim() || !speaker) return raw;
    const want = resolveSpeakerKey(speaker, characters);
    if (!want) return raw;
    const { speaker: prefix, rest } = parseSpeakerPrefix(raw, characters);
    if (!prefix) return raw;
    const got = resolveSpeakerKey(prefix, characters) || String(prefix).trim().toLowerCase();
    if (got === want) return rest;
    return raw;
}

export function annotateDialogueHeaders(blocks, characters = [], { soleNpcName = '' } = {}) {
    const soleKey = soleNpcName
        ? resolveSpeakerKey(soleNpcName, characters) || String(soleNpcName).trim().toLowerCase()
        : '';

    // First pass: merge consecutive dialogue blocks from the same speaker into one.
    const merged = [];
    for (const b of blocks || []) {
        if (
            b.kind === 'dialogue' &&
            merged.length > 0 &&
            merged[merged.length - 1].kind === 'dialogue'
        ) {
            const prev = merged[merged.length - 1];
            const prevKey = resolveSpeakerKey(prev.speaker, characters);
            const thisKey = resolveSpeakerKey(b.speaker, characters);
            if (prevKey && thisKey && prevKey === thisKey) {
                merged[merged.length - 1] = {
                    ...prev,
                    text: `${String(prev.text || '').trimEnd()} ${String(b.text || '').trimStart()}`,
                };
                continue;
            }
        }
        merged.push(b);
    }

    // Second pass: annotate headers.
    let lastDialogueKey = '';
    return merged.map((b) => {
        if (b.kind !== 'dialogue') return b;
        const key = resolveSpeakerKey(b.speaker, characters);
        const hideForOneToOne = Boolean(soleKey && key && key === soleKey);
        const hideDialogueHeader = hideForOneToOne || Boolean(key && key === lastDialogueKey);
        if (key) lastDialogueKey = key;
        const speaker = canonicalSpeakerName(b.speaker, characters) || b.speaker;
        return { ...b, speaker, hideDialogueHeader };
    });
}
