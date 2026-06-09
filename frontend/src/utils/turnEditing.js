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

/** Best-effort round-trip used after manual edits. */
export function plainToPanels(plain) {
    const paras = String(plain || '')
        .split(/\n\s*\n/)
        .map((s) => s.trim())
        .filter(Boolean);
    const panels = [];
    for (const para of paras) {
        const line = para.includes('\n') ? para.replace(/\n+/g, ' ').trim() : para.trim();
        const dq = /^([^:]+):\s*"([^"]*)"\s*$/.exec(line);
        if (dq) {
            panels.push({ type: 'dialogue', speaker: dq[1].trim(), text: dq[2] });
            continue;
        }
        const sq = /^([^:]+):\s*'([^']*)'\s*$/.exec(line);
        if (sq) {
            panels.push({
                type: 'thought',
                speaker: sq[1].trim(),
                text: sq[2],
            });
            continue;
        }
        const bareThought = /^'([^']*)'\s*$/.exec(line);
        if (bareThought) {
            panels.push({ type: 'thought', speaker: '', text: bareThought[1] });
            continue;
        }
        const sys = /^\[system\]\s*(.*)$/i.exec(line);
        if (sys) {
            panels.push({ type: 'system', text: sys[1].trim() });
            continue;
        }
        const imp = /^\*\*([^*]+)\*\*$/.exec(line);
        if (imp) {
            panels.push({ type: 'impact', text: imp[1].trim() });
            continue;
        }
        panels.push({ type: 'narration', text: para });
    }
    return panels;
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
