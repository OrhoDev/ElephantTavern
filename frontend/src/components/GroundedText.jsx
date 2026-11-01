import { useMemo } from 'react';
import CharacterHoverTip, { findCharacterByName } from './CharacterHoverTip';
import ProseColored from './ProseColored';
import FindText from './play/FindText';
import { usePlayPreferences } from '../context/PlayPreferencesProvider';
import { DEFAULT_PROSE_MARKERS } from '../utils/proseMarkers';

function splitByCharacterNames(text, names) {
    if (!text || !names.length) return [{ type: 'text', value: text, start: 0 }];
    const escaped = names.map((n) => n.replace(/[.*+?^${}()|[\]\\]/g, '\\$&'));
    const re = new RegExp(`(${escaped.join('|')})`, 'gi');
    const parts = [];
    let last = 0;
    let m;
    while ((m = re.exec(text)) !== null) {
        if (m.index > last) {
            parts.push({ type: 'text', value: text.slice(last, m.index), start: last });
        }
        parts.push({ type: 'entity', value: m[0], start: m.index });
        last = m.index + m[0].length;
    }
    if (last < text.length) parts.push({ type: 'text', value: text.slice(last), start: last });
    return parts.length ? parts : [{ type: 'text', value: text, start: 0 }];
}

export default function GroundedText({
    text,
    characters = [],
    as: Component = 'span',
    className = '',
    decorateQuotes = true,
    findQuery = '',
    findActiveStart = null,
}) {
    const { proseMarkers } = usePlayPreferences();
    const markers = proseMarkers || DEFAULT_PROSE_MARKERS;
    const names = useMemo(
        () =>
            [...(characters || [])]
                .map((c) => c.name)
                .filter(Boolean)
                .sort((a, b) => b.length - a.length),
        [characters],
    );

    const parts = useMemo(() => splitByCharacterNames(String(text || ''), names), [text, names]);

    const nodes = parts.map((p, i) => {
        const localActive = (
            findQuery
            && findActiveStart != null
            && findActiveStart >= p.start
            && findActiveStart < p.start + p.value.length
        ) ? findActiveStart - p.start : null;
        if (p.type === 'text') {
            return (
                <Component key={i} className={className}>
                    {findQuery ? (
                        <FindText text={p.value} query={findQuery} activeStart={localActive} />
                    ) : (
                        <ProseColored text={p.value} decorateQuotes={decorateQuotes} markers={markers} />
                    )}
                </Component>
            );
        }
        const ch = findCharacterByName(characters, p.value);
        if (!ch) {
            return (
                <Component key={i} className={className}>
                    <ProseColored text={p.value} decorateQuotes={decorateQuotes} markers={markers} />
                </Component>
            );
        }
        return (
            <CharacterHoverTip key={i} character={ch}>
                {findQuery ? (
                    <FindText text={p.value} query={findQuery} activeStart={localActive} />
                ) : p.value}
            </CharacterHoverTip>
        );
    });

    return <span className="grounded-text-root">{nodes}</span>;
}
