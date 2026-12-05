import { parseNarration, sanitizeSpeakerName } from './parser';

/** Hide ghost mechanical lines from the reader (Storybook uses the same filter). */
export function isMechanicalCommandPanel(panel) {
    if (!panel || (panel.type !== 'system' && panel.type !== 'sys_event')) return false;
    const t = String(panel.text || '').trim();
    if (!t) return false;
    return (
        /\bCE\s*[+-]?\d+\s*\.?\s*$/i.test(t)
        || /\btook \d+ damage\.?$/i.test(t)
        || /\bhealed \d+/i.test(t)
        || /^Summoned /i.test(t)
        || /^Removed .+ from scene\.?$/i.test(t)
        || /^No character in scene matching/i.test(t)
        || /^SYSTEM WARNING:/i.test(t)
    );
}

/** Shared turn.panels → Storybook raw panel list (mechanical filter + narration parse). */
export function turnPanelsToMangaRawPanels(turn, characters = []) {
    const rawPanels = [];
    const panels = turn?.panels || [];
    if (panels.length) {
        panels.forEach((p) => {
            if (p.type === 'user_action') return;
            if (p.type === 'narration') {
                if (narrationNeedsClientParse(p.text)) {
                    rawPanels.push(...parseNarration(p.text, { characters }));
                } else {
                    rawPanels.push({ type: 'explanation', text: String(p.text || '').trim() });
                }
            } else if (p.type === 'dialogue') {
                rawPanels.push({
                    type: 'dialogue',
                    speaker: p.speaker,
                    text: p.text,
                    shout: p.text?.endsWith('!'),
                });
            } else if (p.type === 'thought') {
                rawPanels.push({ type: 'thought', speaker: p.speaker, text: p.text });
            } else if (p.type === 'impact') {
                const cleanText = String(p.text || '').replace(/[*💥]/gu, '').trim();
                if (cleanText.includes(' 0 ')) return;
                const wordCount = cleanText.split(/\s+/).length;
                const hasDigit = /\d/.test(cleanText);
                if (wordCount <= 4 && !hasDigit) rawPanels.push({ type: 'impact', text: cleanText });
                else rawPanels.push({ type: 'exclamation', text: cleanText });
            } else if (p.type === 'system' || p.type === 'sys_event') {
                if (isMechanicalCommandPanel(p)) return;
                rawPanels.push({ type: 'sys_event', text: String(p.text || '').replace('⚙️', '').trim() });
            } else if (p.type === 'explanation') {
                rawPanels.push({ type: 'explanation', text: String(p.text || '').trim() });
            }
        });
    } else {
        const fallback = turn?.narration || turn?.text || '';
        if (narrationNeedsClientParse(fallback)) {
            rawPanels.push(...parseNarration(fallback, { characters }));
        } else if (String(fallback).trim()) {
            rawPanels.push({ type: 'explanation', text: String(fallback).trim() });
        }
    }
    const wu = String(turn?.world_update || '').trim();
    if (wu && wu.toLowerCase() !== 'none.' && wu !== '') {
        rawPanels.push({ type: 'world_update', text: wu });
    }
    return rawPanels;
}

const MANGA_PANEL_CACHE = new Map();
const MANGA_PANEL_CACHE_MAX = 200;

export function getTurnParseKey(turn) {
    const turnNo = turn?.turn ?? turn?.turn_count ?? '';
    const draft = turn?.active_draft_index ?? 0;
    const panelCount = (turn?.panels || []).length;
    const narrLen = String(turn?.narration_text || turn?.narration || turn?.text || '').length;
    return `${turnNo}|${draft}|${panelCount}|${narrLen}`;
}

/** Cached manga panel expansion for virtualized re-renders. */
export function getMangaRawPanelsCached(turn, characters = []) {
    const rosterKey = (characters || []).map((c) => String(c?.name || '').trim()).join('\u001f');
    const cacheKey = `${getTurnParseKey(turn)}::${rosterKey}`;
    if (MANGA_PANEL_CACHE.has(cacheKey)) {
        return MANGA_PANEL_CACHE.get(cacheKey);
    }
    const value = turnPanelsToMangaRawPanels(turn, characters);
    if (MANGA_PANEL_CACHE.size >= MANGA_PANEL_CACHE_MAX) {
        const firstKey = MANGA_PANEL_CACHE.keys().next().value;
        MANGA_PANEL_CACHE.delete(firstKey);
    }
    MANGA_PANEL_CACHE.set(cacheKey, value);
    return value;
}

/** Live narrator wire tags: ``<Ren Carver>…</>`` (also ``&</>`` / named closes). */
const TAGGED_SPEECH_RE = /<\s*([^<>/][^<>]{0,80}?)\s*>([\s\S]*?)&?\s*<\/\s*(?:\1)?\s*>/gi;

function looksLikeTaggedSpeech(raw) {
    TAGGED_SPEECH_RE.lastIndex = 0;
    return TAGGED_SPEECH_RE.test(String(raw || ''));
}

/** Split ``<Name>speech</>`` into dialogue strips; leave surrounding prose as narration. */
export function parseTaggedProseToPlayBlocks(raw, { characters = [], userCharacterName = '' } = {}) {
    const src = String(raw || '');
    if (!src.trim() || !looksLikeTaggedSpeech(src)) return null;
    const blocks = [];
    let cursor = 0;
    TAGGED_SPEECH_RE.lastIndex = 0;
    let match;
    while ((match = TAGGED_SPEECH_RE.exec(src)) !== null) {
        const before = src.slice(cursor, match.index).trim();
        if (before) blocks.push({ kind: 'narration', text: before });
        const label = String(match[1] || '').trim();
        const speech = String(match[2] || '').replace(/\s+/g, ' ').trim();
        const speaker = sanitizeSpeakerName(label, characters);
        const user = String(userCharacterName || '').trim().toLowerCase();
        if (speech && speaker && (!user || speaker.toLowerCase() !== user)) {
            blocks.push({ kind: 'dialogue', speaker, text: speech, framed: true });
        } else if (speech && !speaker) {
            blocks.push({ kind: 'narration', text: speech });
        }
        cursor = match.index + match[0].length;
    }
    const after = src.slice(cursor).trim();
    if (after) blocks.push({ kind: 'narration', text: after });
    return blocks.length ? blocks : null;
}

/**
 * Progressive stream display: format closed ``<Name>…</>`` spans only.
 * Avoids full mixed-prose parsing (Name: "…") so half-open lines do not flicker.
 */
export function streamingNarrationToPlayBlocks(raw, { characters = [], userCharacterName = '' } = {}) {
    const src = String(raw || '').trim();
    if (!src) return [];
    const tagged = parseTaggedProseToPlayBlocks(src, { characters, userCharacterName });
    if (tagged) return tagged;
    return [{ kind: 'narration', text: src }];
}

/** True when client-side mixed-prose parsing can change structure beyond plain narration. */
export function narrationNeedsClientParse(raw) {
    const src = String(raw || '').trim();
    if (!src) return false;
    if (looksLikeTaggedSpeech(src)) return true;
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
    if (panel.type === 'action' || panel.type === 'thought') {
        return { kind: 'narration', text };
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
    const tagged = parseTaggedProseToPlayBlocks(src, { characters, userCharacterName });
    if (tagged) return tagged;
    if (!narrationNeedsClientParse(src)) {
        return [{ kind: 'narration', text: src }];
    }
    return parseNarration(src, { characters, userCharacterName })
        .map((p) => panelToPlayBlock(p, characters))
        .filter(Boolean);
}
