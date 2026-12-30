/**
 * Out-of-character player directives (OOC).
 * Mirrors engine/ooc.py — keep patterns in sync.
 */

const PAREN_OOC_RE = /\(\s*ooc\s*:\s*([^)]+?)\)/gi;
const BRACKET_OOC_RE = /\[\[\s*ooc\s*:\s*(.+?)\]\]/gi;
const SLASH_LINE_RE = /^\s*\/ooc(?:\s+(.*))?$/i;
const SLASH_INLINE_RE = /^(.*?)\s+\/ooc(?:\s+(.*))?$/i;
const SLASH_ONLY_RE = /^\/ooc(?:\s+(.*))?$/i;

/**
 * @param {string} raw
 * @returns {{ ic: string, ooc: string }}
 */
export function splitPlayerOoc(raw) {
    let text = String(raw || '');
    if (!text.trim()) return { ic: '', ooc: '' };

    const chunks = [];

    text = text.replace(PAREN_OOC_RE, (_, note) => {
        const n = String(note || '').trim();
        if (n) chunks.push(n);
        return ' ';
    });
    text = text.replace(BRACKET_OOC_RE, (_, note) => {
        const n = String(note || '').trim();
        if (n) chunks.push(n);
        return ' ';
    });

    const stripped = text.trim();
    // Only a single-line message can be OOC-only; when more lines follow the
    // directive they are in-character and must survive the split.
    const only = stripped.includes('\n') ? null : stripped.match(SLASH_ONLY_RE);
    if (only) {
        const note = String(only[1] || '').trim();
        if (note) chunks.push(note);
        return { ic: '', ooc: chunks.join(' ').trim() };
    }

    const kept = [];
    for (const line of text.split('\n')) {
        const lineMatch = line.match(SLASH_LINE_RE);
        if (lineMatch) {
            const note = String(lineMatch[1] || '').trim();
            if (note) chunks.push(note);
            continue;
        }
        const inline = line.match(SLASH_INLINE_RE);
        if (inline && String(inline[1] || '').trim()) {
            kept.push(inline[1].replace(/\s+$/, ''));
            const note = String(inline[2] || '').trim();
            if (note) chunks.push(note);
            continue;
        }
        kept.push(line);
    }

    const ic = kept
        .join('\n')
        .replace(/[ \t]+\n/g, '\n')
        .replace(/\n{3,}/g, '\n\n')
        .replace(/[ \t]{2,}/g, ' ')
        .trim();
    return { ic, ooc: chunks.join(' ').trim() };
}

export function isOocSlashCommand(raw) {
    const t = String(raw || '').trim();
    if (!t) return false;
    return t.split(/\s+/, 1)[0].toLowerCase() === '/ooc';
}

/** True for a slash line that only changes something. `/ooc`, `/use Name` and `/roll I climb` are answered by the narrator. */
export function isMechanicalSlashCommand(raw) {
    const t = String(raw || '').trim();
    if (!t.startsWith('/')) return false;
    return !isOocSlashCommand(t) && !/^\/(?:use|roll)\s+\S/i.test(t);
}

/**
 * Pull (OOC: …) / [[ooc: …]] out of narrator/AI display blocks so the UI can
 * render them with the same chrome as player OOC. Slash `/ooc` is player-only.
 * @param {Array<{ kind?: string, text?: string }>} blocks
 * @returns {{ blocks: typeof blocks, ooc: string }}
 */
export function stripOocFromDisplayBlocks(blocks) {
    const notes = [];
    const out = [];
    for (const b of blocks || []) {
        const raw = String(b?.text || '');
        if (!raw) {
            out.push(b);
            continue;
        }
        // Reuse paren/bracket extraction; ignore slash forms on AI text.
        let text = raw;
        const chunks = [];
        text = text.replace(PAREN_OOC_RE, (_, note) => {
            const n = String(note || '').trim();
            if (n) chunks.push(n);
            return ' ';
        });
        text = text.replace(BRACKET_OOC_RE, (_, note) => {
            const n = String(note || '').trim();
            if (n) chunks.push(n);
            return ' ';
        });
        if (!chunks.length) {
            out.push(b);
            continue;
        }
        notes.push(...chunks);
        const ic = text
            .replace(/[ \t]+\n/g, '\n')
            .replace(/\n{3,}/g, '\n\n')
            .replace(/[ \t]{2,}/g, ' ')
            .trim();
        if (ic) out.push({ ...b, text: ic });
    }
    return { blocks: out, ooc: notes.join(' ').trim() };
}
