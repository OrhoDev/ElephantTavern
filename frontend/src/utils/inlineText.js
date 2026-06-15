/** Join UI metadata fragments (no middle-dot separators). */
export function joinMeta(parts) {
    return (parts || [])
        .map((p) => String(p ?? '').trim())
        .filter(Boolean)
        .join(' — ');
}

/** Join inline list items with commas. */
export function joinList(parts) {
    return (parts || [])
        .map((p) => String(p ?? '').trim())
        .filter(Boolean)
        .join(', ');
}
