import { parseNarration } from './parser';

/**
 * Helpers for inline edit of turns (panels ↔ editable plain text).
 */

export function aiBlocksFromTurn(turn) {
    const blocks = [];
    const panels = turn?.panels || [];
    if (panels.length) {
        for (const p of panels) {
            if (p.type === 'user_action') continue;
            if (p.type === 'dialogue')
                blocks.push({ kind: 'dialogue', speaker: p.speaker || 'NPC', text: p.text || '' });
            else if (p.type === 'thought')
                blocks.push({ kind: 'thought', speaker: p.speaker || null, text: p.text || '' });
            else if (p.type === 'impact' || p.type === 'exclamation')
                blocks.push({ kind: 'impact', text: p.text || '' });
            else if (p.type === 'system' || p.type === 'sys_event')
                blocks.push({ kind: 'system', text: p.text || '' });
            else if (p.type === 'narration' || p.type === 'explanation')
                blocks.push({ kind: 'narration', text: p.text || '' });
        }
        return blocks;
    }

    const raw = typeof turn?.narration_text === 'string' ? turn.narration_text : '';
    if (raw.trim()) {
        raw
            .split('\n')
            .map((s) => s.trim())
            .filter(Boolean)
            .forEach((line) => blocks.push({ kind: 'narration', text: line }));
    }
    return blocks;
}

export function blocksToEditablePlain(blocks) {
    return (blocks || [])
        .map((b) => {
            if (b.kind === 'dialogue')
                return `${String(b.speaker || 'NPC').trim()}: "${String(b.text || '').replace(/"/g, "'")}"`;
            if (b.kind === 'thought') {
                const sp = String(b.speaker || '').trim();
                const body = String(b.text || '');
                return sp ? `${sp}: '${body}'` : `'${body}'`;
            }
            if (b.kind === 'system') return `[system] ${b.text}`;
            if (b.kind === 'impact') return `**${b.text}**`;
            return String(b.text || '').trim();
        })
        .filter(Boolean)
        .join('\n\n');
}

/** Roster-aware round-trip used after manual edits. Same parser as reader mode. */
export function plainToPanels(plain, { characters = [], userCharacterName = '' } = {}) {
    return parseNarration(String(plain || ''), { characters, userCharacterName });
}

/** User message text for a turn number (rewind → input draft). */
export function userInputFromTurnLog(turnLog, turnNo) {
    const n = Number(turnNo);
    if (!Number.isFinite(n) || n < 1) return '';

    const entry = (turnLog || []).find((e) => Number(e?.turn ?? e?.turn_count) === n);
    if (!entry) return '';

    const direct = String(entry.user_input ?? '').trim();
    if (direct) return direct;

    const panels = entry.panels;
    if (!Array.isArray(panels)) return '';

    const ua = panels.find((p) => p?.type === 'user_action');
    if (!ua?.text) return '';

    const text = String(ua.text).trim();
    const labeled = /^[^:]+:\s*(.+)$/.exec(text);
    return (labeled ? labeled[1] : text).trim();
}
