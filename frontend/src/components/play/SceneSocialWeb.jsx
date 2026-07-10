import { useEffect, useMemo, useState } from 'react';
import { API_BASE } from '../../utils/apiBase';
import RelationshipEdgeRow from './RelationshipEdgeRow';
import {
    incomingViewsForSubject,
    parseRelationshipEdges,
    parseRelationshipLabel,
    relationshipsFromCharacter,
} from './relationshipEdgeUi';

const normName = (name) => String(name || '').trim().toLowerCase();

/** Relationships for a character sheet or scene graph. */
export default function SceneSocialWeb({
    refreshKey = 0,
    subjectName = '',
    character = null,
    variant = 'panel',
}) {
    const [data, setData] = useState(null);
    const [loading, setLoading] = useState(false);

    const focalName = String(character?.name || subjectName || '').trim();
    const ownRows = useMemo(() => relationshipsFromCharacter(character), [character]);
    const useCharacterData = ownRows.length > 0 || Boolean(character?.state?.relationships);

    useEffect(() => {
        let cancelled = false;
        setLoading(true);
        fetch(`${API_BASE}/api/world_web`)
            .then((r) => {
                if (!r.ok) throw new Error(String(r.status));
                return r.json();
            })
            .then((d) => {
                if (!cancelled) setData(d && typeof d === 'object' ? d : null);
            })
            .catch(() => {
                if (!cancelled) setData(null);
            })
            .finally(() => {
                if (!cancelled) setLoading(false);
            });
        return () => {
            cancelled = true;
        };
    }, [refreshKey]);

    const graphRows = useMemo(() => parseRelationshipEdges(data), [data]);
    const incomingByPartner = useMemo(
        () => incomingViewsForSubject(graphRows, focalName),
        [graphRows, focalName],
    );

    const displayRows = useMemo(() => {
        if (useCharacterData) return ownRows;
        if (!focalName) return [];
        return graphRows
            .filter((row) => normName(row.from) === normName(focalName))
            .map((row) => {
                const { role, stance } = parseRelationshipLabel(row.label);
                return {
                    target: row.to,
                    role,
                    stance: stance || row.label,
                };
            });
    }, [useCharacterData, ownRows, focalName, graphRows]);

    const allSceneEdges = useMemo(() => {
        if (focalName) return [];
        return graphRows
            .map((row) => {
                const { role, stance } = parseRelationshipLabel(row.label);
                return {
                    target: row.to,
                    role,
                    stance: stance || row.label,
                    from: row.from,
                };
            })
            .sort((a, b) => {
                const ak = `${a.from}|${a.target}|${a.stance}`;
                const bk = `${b.from}|${b.target}|${b.stance}`;
                return ak.localeCompare(bk, undefined, { sensitivity: 'base' });
            });
    }, [graphRows, focalName]);

    if (loading && !data && !useCharacterData) {
        return <p className="wing-muted wing-social-web-empty">Loading relationships…</p>;
    }

    if (focalName) {
        if (!displayRows.length) {
            return (
                <p className="wing-muted wing-social-web-empty">
                    No relationship edges for this character yet.
                </p>
            );
        }
        const dense = variant === 'panel';
        return (
            <div className="wing-social-web">
                {displayRows.map((row) => {
                    const incoming = variant === 'modal'
                        ? incomingByPartner.get(normName(row.target))
                        : null;
                    const reciprocal = incoming
                        ? { ...incoming, target: focalName }
                        : null;
                    return (
                        <RelationshipEdgeRow
                            key={row.target}
                            target={row.target}
                            role={row.role}
                            stance={row.stance}
                            dense={dense}
                            reciprocal={reciprocal}
                        />
                    );
                })}
            </div>
        );
    }

    if (!allSceneEdges.length) {
        return (
            <p className="wing-muted wing-social-web-empty">
                No relationship edges in scene data yet. Add them in Studio or let play evolve them via analyst extractions.
            </p>
        );
    }

    return (
        <div className="wing-social-web">
            {allSceneEdges.map((row) => (
                <div key={`${row.from}-${row.target}-${row.stance}`} className="wing-rel-scene-row">
                    <span className="wing-rel-scene-from">{row.from}</span>
                    <RelationshipEdgeRow
                        target={row.target}
                        role={row.role}
                        stance={row.stance}
                        dense
                    />
                </div>
            ))}
        </div>
    );
}
