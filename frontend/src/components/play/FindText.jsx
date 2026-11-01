/** Mark every occurrence of `query` in `text`. `activeStart` is the current hit. */
export default function FindText({ text, query, activeStart = null }) {
    const raw = String(text ?? '');
    const needle = String(query || '');
    if (!needle || !raw) return raw;
    const folded = raw.toLowerCase();
    const want = needle.toLowerCase();
    const nodes = [];
    let cursor = 0;
    let key = 0;
    while (cursor < raw.length) {
        const at = folded.indexOf(want, cursor);
        if (at < 0) {
            nodes.push(raw.slice(cursor));
            break;
        }
        if (at > cursor) nodes.push(raw.slice(cursor, at));
        const active = activeStart === at;
        nodes.push(
            <mark
                key={key}
                className={`play-find-mark${active ? ' play-find-mark--active' : ''}`}
            >
                {raw.slice(at, at + needle.length)}
            </mark>,
        );
        key += 1;
        cursor = at + needle.length;
    }
    return nodes;
}
