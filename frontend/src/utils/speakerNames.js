/** Reject pronouns, roles, and prose fragments mis-parsed as speaker names. */

import { findCharacterByName } from '../components/CharacterHoverTip';

const PRONOUN_SPEAKERS = new Set([
    'i', 'you', 'he', 'him', 'his', 'she', 'her', 'hers', 'they', 'them', 'their', 'theirs',
    'it', 'its', 'we', 'us', 'our', 'ours', 'me', 'my', 'mine', 'your', 'yours',
    'one', 'someone', 'somebody', 'everyone', 'anyone', 'nobody', 'who', 'whom', 'whose',
    'this', 'that', 'these', 'those', 'here', 'there',
]);

const ROLE_SPEAKERS = new Set([
    'traveler', 'friend', 'stranger', 'vagrant', 'scout', 'officer', 'guard', 'guards',
    'man', 'woman', 'boy', 'girl', 'voice', 'figure', 'speaker', 'narrator', 'npc',
]);

const ATTR_VERBS =
    'says|said|speaks|spoke|speak|shouts|shouted|barks|barked|murmurs|murmured|whispers|whispered|calls|called|asks|asked|replies|replied|snaps|snapped|growls|growled|snarls|snarled|demands|demanded|mutters|muttered|drawls|drawled|breathes|breathed|commands|commanded|adds|added|continues|continued|offers|offered|warns|warned|notes|noted|tells|told|states|stated';

function rosterNames(characters) {
    return (characters || []).map((c) => String(c?.name || '').trim()).filter(Boolean);
}

export { rosterNames };

function isPlayerName(name, userCharacterName) {
    const raw = String(name || '').trim().toLowerCase();
    const user = String(userCharacterName || '').trim().toLowerCase();
    return Boolean(raw && user && raw === user);
}

function matchesRoster(name, roster) {
    const low = String(name || '').trim().toLowerCase();
    if (!low) return false;
    return roster.some((r) => {
        const rl = r.toLowerCase();
        if (low === rl || low.endsWith(rl) || rl.endsWith(low)) return true;
        const first = rl.split(/\s+/).filter(Boolean)[0] || '';
        return first.length >= 2 && low === first;
    });
}

export function isInvalidSpeakerName(name, characters = []) {
    const raw = String(name || '').trim();
    if (!raw) return true;

    const low = raw.toLowerCase();
    const words = low.split(/\s+/).filter(Boolean);

    if (words.length === 1) {
        if (PRONOUN_SPEAKERS.has(words[0]) || ROLE_SPEAKERS.has(words[0])) return true;
        if (matchesRoster(raw, rosterNames(characters))) return false;
        // Lone token must look like a proper name (Title case, 3+ chars; no case in some alphabets).
        if (!/^(?:[\p{Lu}\p{Lt}][\p{L}\p{M}'-]{2,}|\p{Lo}[\p{L}\p{M}'-]*)$/u.test(raw)) return true;
        return false;
    }

    if (rosterNames(characters).some((r) => r.toLowerCase() === low)) return false;

    if (words.some((w) => PRONOUN_SPEAKERS.has(w))) return true;
    if (/\b(as|on|in|at|to|from|with|while|before|after|when|remaining|focus)\b/i.test(raw)) {
        return true;
    }
    if (raw.length > 40 || words.length > 5) return true;

    // Multi-word: require Title-case tokens (e.g. Guild Officer Kesh).
    if (!raw.split(/\s+/).every((w) => /^[\p{Lu}\p{Lt}\p{Lo}][\p{L}\p{M}'-]*$/u.test(w))) {
        return true;
    }
    return false;
}

export function sanitizeSpeakerName(name, characters = []) {
    const raw = String(name || '').trim();
    if (!raw || isInvalidSpeakerName(raw, characters)) return '';
    const ch = findCharacterByName(characters, raw);
    if (ch?.name) return String(ch.name).trim();
    return raw;
}

export function parseSpeakerPrefix(line, characters = []) {
    const m = String(line || '').match(/^([A-Za-z][A-Za-zÀ-ÿ\s'-]{1,40}):\s*/);
    if (!m) return { speaker: null, rest: line };
    const candidate = m[1].trim();
    if (isInvalidSpeakerName(candidate, characters)) {
        return { speaker: null, rest: line };
    }
    return { speaker: candidate, rest: String(line).slice(m[0].length).trim() };
}

export function findLastMentionedCharacter(text, characters = [], userCharacterName = '') {
    const roster = rosterNames(characters).sort((a, b) => b.length - a.length);
    let best = null;
    let bestIdx = -1;
    const hay = String(text || '');
    const hayLow = hay.toLowerCase();
    for (const rn of roster) {
        if (isPlayerName(rn, userCharacterName)) continue;
        let idx = hay.lastIndexOf(rn);
        if (idx > bestIdx) {
            bestIdx = idx;
            best = rn;
        }
        const first = rn.split(/\s+/).filter(Boolean)[0]?.toLowerCase() || '';
        if (first.length >= 2) {
            const re = new RegExp(`(?<![\\p{L}\\p{N}_])${first.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')}(?![\\p{L}\\p{N}_])(?:'s)?`, 'giu');
            let m;
            while ((m = re.exec(hayLow)) !== null) {
                if (m.index > bestIdx) {
                    bestIdx = m.index;
                    best = rn;
                }
            }
        }
    }
    return best;
}

export function findFirstRosterMention(text, characters = [], userCharacterName = '') {
    const roster = rosterNames(characters);
    let best = null;
    let bestIdx = Number.POSITIVE_INFINITY;
    const hayLow = String(text || '').toLowerCase();
    for (const rn of roster) {
        if (isPlayerName(rn, userCharacterName)) continue;
        const idx = hayLow.indexOf(rn.toLowerCase());
        if (idx >= 0 && idx < bestIdx) {
            bestIdx = idx;
            best = rn;
        }
        const first = rn.split(/\s+/).filter(Boolean)[0]?.toLowerCase() || '';
        if (first.length >= 2) {
            const m = hayLow.match(
                new RegExp(`(?<![\\p{L}\\p{N}_])${first.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')}(?![\\p{L}\\p{N}_])(?:'s)?`, 'u'),
            );
            if (m && m.index < bestIdx) {
                bestIdx = m.index;
                best = rn;
            }
        }
    }
    return best;
}

export function inferInlineQuoteSpeaker(
    before,
    between,
    {
        characters = [],
        userCharacterName = '',
        lastMentioned = null,
        quoteIndex = 0,
    } = {},
) {
    const hit =
        inferSpeakerFromAttribution(before, characters, userCharacterName)
        || inferSpeakerFromAfterQuote(between, characters, before);
    if (hit) return hit;
    if (quoteIndex === 0) {
        const first = findFirstRosterMention(before, characters, userCharacterName);
        if (first) return first;
    }
    const tail = before.length > 80 ? before.slice(-80) : before;
    const recent = findLastMentionedCharacter(tail, characters, userCharacterName);
    if (recent) return recent;
    return sanitizeSpeakerName(lastMentioned, characters) || null;
}

export function inferSpeakerFromAttribution(before, characters = [], userCharacterName = '') {
    const text = String(before || '').trim().replace(/[,:;]\s*$/, '');
    if (!text) return null;

    const roster = rosterNames(characters);
    for (const rn of roster.sort((a, b) => b.length - a.length)) {
        if (isPlayerName(rn, userCharacterName)) continue;
        const esc = rn.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
        const re = new RegExp(`${esc}\\s+(?:${ATTR_VERBS})\\b[^"']*$`, 'i');
        if (re.test(text)) return rn;
    }

    const multi = text.match(
        new RegExp(
            `([A-Z][a-zA-ZÀ-ÿ'-]+(?:\\s+[A-Z][a-zA-ZÀ-ÿ'-]+)+)\\s+(?:${ATTR_VERBS})\\b[^"']*$`,
            'i',
        ),
    );
    if (multi) {
        const name = multi[1].trim();
        if (!isInvalidSpeakerName(name, characters) && !isPlayerName(name, userCharacterName)) return name;
    }

    const single = text.match(
        new RegExp(`\\b([A-Z][a-zA-ZÀ-ÿ'-]{2,30})\\s+(?:${ATTR_VERBS})\\b[^"']*$`),
    );
    if (single) {
        const name = single[1].trim();
        if (!isInvalidSpeakerName(name, characters) && !isPlayerName(name, userCharacterName)) return name;
    }

    return null;
}

/** Dialogue followed by "she mutters" / "Mira said" on the same line. */
export function inferSpeakerFromAfterQuote(after, characters = [], before = '') {
    let text = String(after || '').trim().replace(/^,\s*/, '');
    if (!text) return null;

    const named = text.match(
        new RegExp(
            `^([A-Z][a-zA-ZÀ-ÿ'-]+(?:\\s+[A-Z][a-zA-ZÀ-ÿ'-]+)*)\\s+(?:${ATTR_VERBS})\\b`,
            'i',
        ),
    );
    if (named) {
        const name = sanitizeSpeakerName(named[1], characters);
        if (name) return name;
    }

    const pron = text.match(new RegExp(`^(she|he)\\s+(?:${ATTR_VERBS})\\b`, 'i'));
    if (pron) {
        return findLastMentionedCharacter(before, characters) || null;
    }

    return null;
}

export function inferSpeakerFromAttributionBefore(before, characters = [], lastMentioned = null) {
    return (
        inferSpeakerFromAttribution(before, characters)
        || sanitizeSpeakerName(lastMentioned, characters)
        || null
    );
}

/** Strip prose-fiction attribution commas; ensure terminal . ? or ! for speech bubbles. */
export function normalizeDialogueText(text) {
    let t = String(text || '').trim();
    if (!t) return t;
    if (t.endsWith(',')) {
        t = t.slice(0, -1).trimEnd();
    }
    if (t && !/[.!?…]$/.test(t)) {
        t = `${t}.`;
    }
    return t;
}
