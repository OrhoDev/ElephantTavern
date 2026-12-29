const loose = (text) => String(text || '')
    .trim()
    .toLowerCase()
    .replace(/[\s_-]+/g, '_')
    .replace(/^session_(?=.)/, '');

/** "Add N" as a God edit. The engine reads the value as the new total, not as an amount. */
export function addItemOp(entity, items, typed, qty) {
    const wanted = loose(typed);
    const held = (items || []).filter((it) => loose(it?.id) === wanted || loose(it?.name) === wanted);
    const have = held.reduce((sum, it) => sum + (Number(it.qty ?? 1) || 0), 0);
    const key = held[0]?.id || typed.trim().toLowerCase().replace(/\s+/g, '_');
    return {
        op: 'attribute',
        entity,
        key: `inventory.${key}`,
        value: have + Math.max(1, Math.floor(Number(qty)) || 1),
    };
}
