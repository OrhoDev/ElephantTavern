import { useMemo } from 'react';
import LibraryRulesSection from '../library/LibraryRulesSection';

/** Per-session HARD RULE editing: world ceiling + roster character rows. */
export default function PlaySessionRulesScroll({ apiBase, worldName, characters }) {
    const standalone = String(worldName || '').trim().toLowerCase() === 'standalone';

    const rosterNames = useMemo(() => {
        const acc = [];
        for (const c of characters || []) {
            const n = String(c?.name ?? '').trim();
            if (n) acc.push(n);
        }
        return [...new Set(acc)].sort((a, b) => a.localeCompare(b));
    }, [characters]);

    return (
        <div className="play-hard-rules-drawer">
            {!standalone ? (
                <LibraryRulesSection
                    apiBase={apiBase}
                    title="World rules"
                    description="Hard constraints this world must honor — travel limits, powers, fight protocol, and similar."
                    scope="world"
                    scopeKey={worldName}
                    worldId={worldName}
                />
            ) : null}
            {rosterNames.map((n) => (
                <LibraryRulesSection
                    key={n}
                    apiBase={apiBase}
                    title={`${n} rules`}
                    description="Hard constraints for this character only."
                    scope="character"
                    scopeKey={n}
                    worldId={worldName}
                />
            ))}
            {!rosterNames.length ? <p className="wing-muted">Roster empty.</p> : null}
        </div>
    );
}
