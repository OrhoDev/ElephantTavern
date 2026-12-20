/** Parse narrator prompt blocks for Pulled Context diagnostics UI. */

export function stripTagBlock(text) {
    const raw = String(text || '').trim();
    if (!raw) return '';
    const open = raw.match(/^<([A-Za-z][\w:-]*)\b[^>]*>/);
    if (!open) return raw;
    const tag = open[1].replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
    const close = new RegExp(`</${tag}\\s*>\\s*$`, 'i');
    if (!close.test(raw)) return raw;
    return raw.slice(open[0].length).replace(close, '').trim();
}

export function stripNestedPromptTags(text) {
    return String(text || '')
        .replace(/<scene_social_map>[\s\S]*?<\/scene_social_map>/gi, '')
        .replace(/<[^>\s/][^>]*>[\s\S]*?<\/[^>]+>/gi, '')
        .trim();
}

/** Split <active_entities> body into one card per ## Character header. */
export function parseActiveEntityCards(blockText) {
    const body = stripNestedPromptTags(stripTagBlock(blockText));
    if (!body) return [];

    const cards = [];
    let current = null;

    for (const rawLine of body.split('\n')) {
        const line = rawLine.trim();
        if (!line) continue;

        const headerMatch = line.match(/^##\s+(.+)$/);
        if (headerMatch) {
            if (current) cards.push(current);
            current = {
                title: headerMatch[1].trim(),
                lines: [],
            };
            continue;
        }

        if (current) {
            current.lines.push(line);
        }
    }

    if (current) cards.push(current);

    return cards.map((card) => ({
        title: card.title,
        fields: parseMarkdownFields(card.lines),
        body: card.lines.join('\n'),
    }));
}

/** Parse `**Label:** value` lines from a character profile block. */
export function parseMarkdownFields(lines) {
    const fields = [];
    for (const raw of lines || []) {
        const line = String(raw || '').trim();
        if (!line) continue;
        const match = line.match(/^\*\*([^*]+):\*\*\s*(.*)$/);
        if (match) {
            fields.push({ label: match[1].trim(), value: match[2].trim() });
        } else {
            fields.push({ label: '', value: line });
        }
    }
    return fields;
}

export function parseReferencedEntityLines(blockText) {
    const body = stripTagBlock(blockText);
    if (!body) return [];

    return body
        .split('\n')
        .map((line) => line.trim())
        .filter(Boolean)
        .filter((line) => !/^reference-only blurbs/i.test(line))
        .filter((line) => !/^they cannot act/i.test(line))
        .filter((line) => /^\[[a-z_]+\]/i.test(line))
        .map((line) => {
            const match = line.match(/^\[([^\]]+)\]\s*(.*)$/i);
            const kind = (match?.[1] || 'ref').toLowerCase();
            const rest = (match?.[2] || line).trim();
            const dash = rest.indexOf(' - ');
            const title = dash > 0 ? rest.slice(0, dash).trim() : rest.slice(0, 80);
            return { kind, title, body: rest };
        });
}
