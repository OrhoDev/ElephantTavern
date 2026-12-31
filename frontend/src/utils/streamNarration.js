/**
 * The narrator closes every reply with a <ledger> block for the engine.
 * Cut it, including a tag that is still arriving, so it never types out on screen.
 */
export function stripStreamingLedger(raw) {
    const s = String(raw || '').replace(/<\s*ledger\b[\s\S]*$/i, '');
    const open = s.lastIndexOf('<');
    if (open < 0) return s;
    const tail = s.slice(open + 1).trim().toLowerCase();
    return 'ledger'.startsWith(tail) ? s.slice(0, open) : s;
}

// Notes for the engine, and a model's thinking when its server leaves that in the reply.
const ENGINE_LINES = 'scene_update|present';
const ENGINE_BLOCKS = 'think|thinking|analysis|resolved_npc_actions|user_action|turn_frame|world_update';

/**
 * What a reply that is still arriving may show. Tags come in pieces: half of one is held
 * back, notes for the engine are dropped, and open speech is closed so it reads as speech.
 */
export function settleArrivingText(raw) {
    let s = stripStreamingLedger(raw);
    if (/^\s*\{/.test(s)) return '';
    s = s
        .replace(/<[^<>\n]{0,80}$/, '')
        .replace(new RegExp(`<\\s*(${ENGINE_LINES}|${ENGINE_BLOCKS})\\b[^>]*>[\\s\\S]*?<\\s*/\\s*(?:\\1)?\\s*>`, 'gi'), '')
        .replace(new RegExp(`<\\s*(?:${ENGINE_LINES})\\b[^>]*>[^\\n]*`, 'gi'), '')
        .replace(new RegExp(`<\\s*(?:${ENGINE_BLOCKS})\\b[^>]*>[\\s\\S]*$`, 'gi'), '');
    return closeSpeech(s);
}

/** Give each speech tag one closing tag, whatever the model wrote or has not written yet. */
function closeSpeech(text) {
    const parts = text.split(/(<[^<>]+>)/);
    let out = '';
    let open = false;
    parts.forEach((part, i) => {
        if (i % 2 === 0) {
            const blank = part.search(/\n\s*\n/);
            const forgotten = open && blank > 0 && part.slice(0, blank).trim() && !/^<\s*\//.test(parts[i + 1] || '');
            out += forgotten ? `${part.slice(0, blank)}</>${part.slice(blank)}` : part;
            open = open && !forgotten;
            return;
        }
        const closes = /^<\s*\//.test(part);
        if (open) out += '</>';
        if (!closes) out += part;
        open = !closes;
    });
    return open ? `${out}</>` : out;
}

// Visible prose from a partial streamed narrator response
export function extractStreamingNarration(raw) {
    const s = stripStreamingLedger(raw);
    if (!s.trim()) return '';

    // Server chunk NDJSON is already narration prose; skip legacy XML extraction for JSON.
    const head = s.trimStart();
    if (head.startsWith('{') && /"narration"\s*:/.test(head)) {
        return '';
    }

    const open = s.match(/<\s*narration\b[^>]*>/i);
    if (!open) return '';

    let body = s.slice(open.index + open[0].length);
    const close = body.match(/<\s*\/\s*narration\s*>/i);
    if (close) {
        body = body.slice(0, close.index);
    }

    return body
        .replace(/\[SYS_COMMAND:\s*.*?\]/gi, '')
        .replace(/^BEAT\s*\d+:\s*/gim, '')
        .replace(/<\s*world_update\b[^>]*>[\s\S]*?(?:<\s*\/\s*world_update\s*>|$)/gi, '')
        .replace(/<\s*scene_update\b[^>]*>[\s\S]*?(?:<\s*\/\s*scene_update\s*>|$)/gi, '')
        .replace(/<\s*music_mood\b[^>]*>[\s\S]*?(?:<\s*\/\s*music_mood\s*>|$)/gi, '')
        .trim();
}

export function isCharacterDmSession(chatMode, worldName) {
    if (String(chatMode || '').toLowerCase() === 'character_dm') return true;
    const w = String(worldName || '').trim().toLowerCase();
    return w.startsWith('dm_');
}
