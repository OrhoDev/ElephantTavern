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
            <p className="wing-muted play-hard-rules-drawer__intro">
                Constraints are enforced by the Referee before narration. Edit statements here apply to memory entities by
                name (same strings the engine uses).
            </p>
            {!standalone ? (
                <LibraryRulesSection
                    apiBase={apiBase}
                    title="WORLD RULES"
                    scope="world"
                    scopeKey={worldName}
                />
            ) : (
                <p className="wing-muted play-hard-rules-drawer__intro">
                    Standalone character session — only per-character rules apply (no world ceiling).
                </p>
            )}
            {rosterNames.map((n) => (
                <LibraryRulesSection
                    key={n}
                    apiBase={apiBase}
                    title={`RULES — ${n}`}
                    scope="character"
                    scopeKey={n}
                />
            ))}
            {!rosterNames.length ? <p className="wing-muted">No characters on the roster yet.</p> : null}
        </div>
    );
}
