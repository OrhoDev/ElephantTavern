const TALK_CAP = 6;

/**
 * People the setup sheet can open in Talk. Player personas are excluded.
 * A library of your own characters comes first. A fresh install falls back to the shipped cast.
 */
export function pickTalkStarters(catalog) {
    const worlds = new Map(
        (catalog?.worlds || []).map((w) => [
            String(w.id || '').toLowerCase(),
            String(w.display_name || w.name || w.id || '').trim(),
        ]),
    );
    const rows = (catalog?.personas || []).filter(
        (p) => String(p?.type || '').toLowerCase() !== 'persona',
    );
    const hasOwn = rows.some((p) => String(p.world_id || '').toLowerCase() !== 'ashfall_crossing');
    const rank = (p) => {
        const w = String(p.world_id || '').toLowerCase();
        if (!hasOwn) return w === 'ashfall_crossing' ? 0 : 1;
        if (w === 'ashfall_crossing') return 2;
        if (w === 'standalone') return 0;
        return 1;
    };
    const sorted = [...rows].sort((a, b) => {
        const d = rank(a) - rank(b);
        if (d) return d;
        return String(a.name || '').localeCompare(String(b.name || ''));
    });
    const seen = new Set();
    const out = [];
    for (const p of sorted) {
        const charKey = String(p.char_key || p.char_id || '').trim();
        const worldId = String(p.world_id || '').trim() || 'standalone';
        if (!charKey) continue;
        const id = `${worldId}::${charKey}`.toLowerCase();
        if (seen.has(id)) continue;
        seen.add(id);
        out.push({
            name: String(p.name || charKey).trim() || charKey,
            world_id: worldId,
            char_key: charKey,
            world_label: worlds.get(worldId.toLowerCase()) || '',
        });
        if (out.length >= TALK_CAP) break;
    }
    return out;
}
