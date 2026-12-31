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
export function shouldExpandMixedNarrationBlocks(turn) {
    return !(Array.isArray(turn?.panels) && turn.panels.length > 0);
}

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

/** Normalize quoted dialogue for equality checks (echo detection). */
export function normalizeDialogueCompare(text) {
    return String(text || '')
        .trim()
        .replace(/^["“«]+|["”»]+$/g, '')
        .replace(/\s+/g, ' ')
        .trim()
        .toLowerCase();
}

/**
 * Strip one layer of outer dialogue quotes so CSS/marker framing does not
 * stack a second pair on top of model or typed quotes.
 */
export function stripOuterDialogueQuotes(text) {
    let t = String(text || '').trim();
    if (t.length < 2) return String(text || '');
    const pairs = [
        ['"', '"'],
        ['\u201c', '\u201d'],
        ['\u00ab', '\u00bb'],
        ['\u2018', '\u2019'],
    ];
    for (const [open, close] of pairs) {
        if (t.startsWith(open) && t.endsWith(close) && t.length >= open.length + close.length + 1) {
            return t.slice(open.length, t.length - close.length).trim();
        }
    }
    return String(text || '');
}

/**
 * True when an AI dialogue panel is just echoing the player's spoken line.
 * Player speech already has its own bubble — never re-show it under Narrator.
 */
function quotedPlayerLines(userInput) {
    const out = [];
    const re = /["“«]([^"”»]+)["”»]/g;
    let match;
    const src = String(userInput || '');
    while ((match = re.exec(src))) {
        const bit = normalizeDialogueCompare(match[1]);
        if (bit) out.push(bit);
    }
    return out;
}

export function isEchoedPlayerDialogue(panelText, userInput, { speaker = '', userCharacterName = '', characters = [] } = {}) {
    const userKey = resolveSpeakerKey(userCharacterName, characters)
        || String(userCharacterName || '').trim().toLowerCase();
    const speakerKey = resolveSpeakerKey(speaker, characters)
        || String(speaker || '').trim().toLowerCase();
    if (userKey && speakerKey && userKey === speakerKey) return true;

    const spoken = normalizeDialogueCompare(userInput);
    if (!spoken && !quotedPlayerLines(userInput).length) return false;
    // User typed dialogue like "Ren?" — compare against panel body.
    const panel = normalizeDialogueCompare(panelText);
    if (panel && panel === spoken) return true;
    if (panel && quotedPlayerLines(userInput).includes(panel)) return true;
    // Also match when user_input was the whole quoted line.
    const userAsDialogue = normalizeDialogueCompare(
        String(userInput || '').trim().replace(/^["“«]|["”»]$/g, ''),
    );
    return Boolean(userAsDialogue && panel && panel === userAsDialogue);
}

/**
 * Drop a trailing standalone quote that merely repeats the player's last line.
 */
const LEAKED_ENGINE_TAGS = [
    'resolved_npc_actions',
    'user_action',
    'turn_frame',
    'scene_update',
    'present',
    'world_update',
    'analysis',
];

/** Drop engine prompt blocks the narrator echoed into the story. */
export function stripLeakedEngineTags(text) {
    let out = String(text || '');
    for (const tag of LEAKED_ENGINE_TAGS) {
        const re = new RegExp(`<\\s*${tag}\\b[^>]*>[\\s\\S]*?<\\s*/\\s*${tag}\\s*>`, 'gi');
        out = out.replace(re, '');
    }
    return out.replace(/[ \t]{2,}/g, ' ').replace(/\n{3,}/g, '\n\n').trim();
}

export function stripTrailingEchoedUserQuote(narration, userInput) {
    const spoken = normalizeDialogueCompare(userInput);
    if (!spoken) return String(narration || '');
    const src = String(narration || '');
    const re = /\n?\s*["“«]([^"”»]+)["”»]\s*$/;
    const m = src.match(re);
    if (!m) return src;
    if (normalizeDialogueCompare(m[1]) !== spoken) return src;
    return src.slice(0, m.index).replace(/\s+$/, '');
}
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
