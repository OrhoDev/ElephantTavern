/** Parse `/api/world_web` character edges into directed relationship rows. */
export function parseRelationshipEdges(data) {
    const edges = Array.isArray(data?.edges) ? data.edges : [];
    const nodes = Array.isArray(data?.nodes) ? data.nodes : [];
    const labelById = Object.fromEntries(nodes.map((n) => [n.id, n.label || n.id]));
    const rows = [];

    for (const e of edges) {
        const label = String(e.label || '').trim();
        if (!label || label === 'present' || label === 'timeline') continue;
        const src = String(e.source || '');
        const tgt = String(e.target || '');
        if (!src.startsWith('char:') || !tgt.startsWith('char:')) continue;
        const from = labelById[src] || src.replace(/^char:/, '').replace(/_/g, ' ');
        const to = labelById[tgt] || tgt.replace(/^char:/, '').replace(/_/g, ' ');
        rows.push({ from, to, label });
    }
    return rows;
}

/** Split stored relationship text into stable role vs dynamic stance. */
export function parseRelationshipLabel(raw) {
    const text = String(raw || '').trim();
    if (!text) return { role: '', stance: '' };
    const match = text.match(/^(.+?)\s*\(([^)]+)\)\s*$/);
    if (match) {
        return {
            role: formatRoleLabel(match[1]),
            stance: match[2].trim(),
        };
    }
    return { role: '', stance: text };
}

export function formatRoleLabel(role) {
    return String(role || '')
        .split('/')
        .map((part) => part.trim())
        .filter(Boolean)
        .join(' / ');
}

/** Outgoing edges from a character card (`state.relationships`). */
export function relationshipsFromCharacter(character) {
    const rels = character?.state?.relationships;
    if (!rels || typeof rels !== 'object') return [];
    return Object.entries(rels)
        .map(([target, raw]) => {
            const { role, stance } = parseRelationshipLabel(raw);
            return {
                target: String(target).trim(),
                role,
                stance: stance || String(raw || '').trim(),
                raw: String(raw || '').trim(),
            };
        })
        .filter((row) => row.target)
        .sort((a, b) =>
            a.target.localeCompare(b.target, undefined, { sensitivity: 'base' }),
        );
}

const normName = (name) => String(name || '').trim().toLowerCase();

/** Other characters' stances toward the focal subject (from world_web). */
export function incomingViewsForSubject(rows, subjectName) {
    const subjKey = normName(subjectName);
    if (!subjKey) return new Map();
    const byPartner = new Map();
    for (const row of rows) {
        if (normName(row.to) !== subjKey) continue;
        const partner = String(row.from || '').trim();
        if (!partner) continue;
        const { role, stance } = parseRelationshipLabel(row.label);
        byPartner.set(normName(partner), {
            from: partner,
            role,
            stance: stance || row.label,
        });
    }
    return byPartner;
}
