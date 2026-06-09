/** Expand SillyTavern-style and authoring placeholders for display. */
export function expandDialoguePlaceholders(text, { user = '', character = '', world = '' } = {}) {
    if (text == null || text === '') return '';
    let t = String(text);
    const u = String(user || '').trim() || 'the user';
    const c = String(character || '').trim() || 'the character';
    const w = String(world || '').trim() || 'this setting';
    const pairs = [
        ['{{user}}', u],
        ['{{char}}', c],
        ['{{Char}}', c],
        ['{{User}}', u === 'the user' ? 'The user' : u],
        ['{{USER}}', u],
        ['{{CHAR}}', c],
        ['{user}', u],
        ['{character}', c],
        ['{world}', w],
    ];
    for (const [token, value] of pairs) {
        t = t.split(token).join(value);
    }
    return t;
}

function stageHeader(row) {
    const stage = String(row?.stage || 'stage').trim();
    const provider = String(row?.provider || '').trim();
    const model = String(row?.model || '').trim();
    if (row?.skipped) {
        const reason = String(row?.reason || '').trim();
        return `=== ${stage} (skipped${reason ? `: ${reason}` : ''}) ===`;
    }
    if (provider && model) return `=== ${stage} [${provider}/${model}] ===`;
    if (provider) return `=== ${stage} [${provider}] ===`;
    return `=== ${stage} ===`;
}

/** Build one plain-text dump of all captured LLM payloads for a turn. */
export function collectRawModelOutput(diagnostics) {
    if (!diagnostics || typeof diagnostics !== 'object') return '';
    const parts = [];
    const stages = Array.isArray(diagnostics.llm_raw_responses) ? diagnostics.llm_raw_responses : [];
    if (stages.length) {
        for (const row of stages) {
            const content = String(row?.content ?? '');
            if (content.trim()) {
                parts.push(`${stageHeader(row)}\n${content}`);
            } else if (row?.skipped) {
                parts.push(stageHeader(row));
            }
        }
        return parts.join('\n\n');
    }
    if (diagnostics.npc_decisions_raw) {
        parts.push(`=== intent ===\n${String(diagnostics.npc_decisions_raw)}`);
    }
    if (diagnostics.validation_raw_response) {
        parts.push(`=== referee ===\n${String(diagnostics.validation_raw_response)}`);
    }
    if (diagnostics.raw_response) {
        parts.push(`=== narrator ===\n${String(diagnostics.raw_response)}`);
    }
    return parts.join('\n\n');
}
