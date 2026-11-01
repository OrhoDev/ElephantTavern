import { aiBlocksFromTurn } from './turnEditing';
import { splitPlayerOoc, stripOocFromDisplayBlocks } from './ooc';
import { userBodyForPlay, parseUserInputSegments } from './userInputSegments';
import { stripLeadingSpeakerPrefix, stripOuterDialogueQuotes } from './dialogueDisplay';
import { wrapPair } from './proseMarkers';

export function userSegmentSearchText(seg, markers) {
    if (!seg) return '';
    if (seg.type === 'dialogue') {
        const { open, close } = wrapPair((markers && markers.dialogue) || '');
        return (open || close) ? stripOuterDialogueQuotes(seg.text) : String(seg.text || '');
    }
    return String(seg.text || '');
}

export function blockSearchText(block, characters = []) {
    const raw = String(block?.text || '');
    if (block?.kind === 'dialogue') {
        return stripOuterDialogueQuotes(
            stripLeadingSpeakerPrefix(raw, block.speaker, characters),
        );
    }
    return raw;
}

/** Visible strings a find bar can mark, in reading order. */
export function collectTurnPieces(turn, { userName = '', markers = null, characters = [] } = {}) {
    const pieces = [];
    const { ic, ooc } = splitPlayerOoc(String(turn?.user_input || ''));
    const body = userBodyForPlay(ic, userName, markers);
    parseUserInputSegments(body, markers).forEach((seg, index) => {
        const text = userSegmentSearchText(seg, markers);
        if (text) pieces.push({ part: `user:${index}`, text });
    });
    if (String(ooc || '').trim()) pieces.push({ part: 'ooc', text: String(ooc).trim() });
    const { blocks, ooc: aiOoc } = stripOocFromDisplayBlocks(aiBlocksFromTurn(turn));
    blocks.forEach((block, index) => {
        const text = blockSearchText(block, characters);
        if (String(text || '').trim()) pieces.push({ part: `block:${index}`, text });
    });
    if (String(aiOoc || '').trim()) pieces.push({ part: 'ai-ooc', text: String(aiOoc).trim() });
    return pieces;
}

export function findTranscriptHits(turns, query, options = {}) {
    const needle = String(query || '').trim();
    if (!needle) return [];
    const lower = needle.toLowerCase();
    const hits = [];
    (turns || []).forEach((turn, idx) => {
        for (const piece of collectTurnPieces(turn, options)) {
            const hay = String(piece.text || '');
            const folded = hay.toLowerCase();
            let from = 0;
            while (from < folded.length) {
                const at = folded.indexOf(lower, from);
                if (at < 0) break;
                hits.push({
                    idx,
                    part: piece.part,
                    start: at,
                    length: needle.length,
                });
                from = at + Math.max(lower.length, 1);
            }
        }
    });
    return hits;
}
