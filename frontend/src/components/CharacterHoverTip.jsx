/** Character name resolution for dialogue; hover stat cards removed (cast HUD is canonical). */

export function findCharacterByName(characters, name) {
    const l = String(name || '').trim().toLowerCase();
    if (!l) return undefined;
    const list = characters || [];
    const byName = list.find((c) => String(c.name || '').trim().toLowerCase() === l);
    if (byName) return byName;
    const byId = list.find((c) => String(c.character_id || '').trim().toLowerCase() === l);
    if (byId) return byId;
    const byFirst = list.find((c) => {
        const nm = String(c.name || '').trim().toLowerCase();
        const first = nm.split(/\s+/).filter(Boolean)[0] || '';
        return first.length >= 2 && first === l;
    });
    if (byFirst) return byFirst;

    let best = null;
    for (const c of list) {
        const nm = String(c.name || '').trim();
        if (!nm) continue;
        const nl = nm.toLowerCase();
        if (nl === l || nl.includes(l) || l.includes(nl)) {
            if (!best || nm.length > String(best.name || '').length) best = c;
        }
    }
    if (best) return best;

    const lastMatches = list.filter((c) => {
        const parts = String(c.name || '').trim().toLowerCase().split(/\s+/).filter(Boolean);
        const last = parts[parts.length - 1] || '';
        return last.length >= 3 && last === l;
    });
    if (lastMatches.length === 1) return lastMatches[0];

    return undefined;
}

export default function CharacterHoverTip({ children, className = '', rootClassName = '' }) {
    const cls = [className, rootClassName].filter(Boolean).join(' ');
    if (cls) return <span className={cls}>{children}</span>;
    return children;
}
