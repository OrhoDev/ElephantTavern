import { useEffect, useMemo, useState } from 'react';
import { API_BASE } from '../../utils/apiBase';

/** Live relationship graph from `/api/world_web` (scene roster + state.relationships). */
export default function SceneSocialWeb({ refreshKey = 0 }) {
    const [data, setData] = useState(null);
    const [loading, setLoading] = useState(false);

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

    const groups = useMemo(() => {
        const edges = Array.isArray(data?.edges) ? data.edges : [];
        const nodes = Array.isArray(data?.nodes) ? data.nodes : [];
        const labelById = Object.fromEntries(nodes.map((n) => [n.id, n.label || n.id]));
        const bySource = new Map();
        for (const e of edges) {
            const label = String(e.label || '').trim();
            if (!label || label === 'present' || label === 'timeline') continue;
            const src = String(e.source || '');
            const tgt = String(e.target || '');
            if (!src.startsWith('char:') || !tgt.startsWith('char:')) continue;
            const srcName = labelById[src] || src.replace(/^char:/, '').replace(/_/g, ' ');
            const tgtName = labelById[tgt] || tgt.replace(/^char:/, '').replace(/_/g, ' ');
            if (!bySource.has(srcName)) bySource.set(srcName, []);
            bySource.get(srcName).push({ target: tgtName, stance: label });
        }
        return [...bySource.entries()].map(([name, links]) => ({ name, links }));
    }, [data]);

    if (loading && !data) {
        return <p className="wing-muted wing-social-web-empty">Loading relationships…</p>;
    }
    if (!groups.length) {
        return (
            <p className="wing-muted wing-social-web-empty">
                No relationship edges in scene data yet. Add them in Studio or let play evolve them via
                analyst extractions.
            </p>
        );
    }

    return (
        <div className="wing-social-web">
            {groups.map(({ name, links }) => (
                <div key={name} className="wing-social-web-group">
                    <div className="wing-social-web-subject">{name}</div>
                    <ul className="wing-social-web-list">
                        {links.map((l, i) => (
                            <li key={`${l.target}-${i}`}>
                                <span className="wing-social-web-target">{l.target}</span>
                                <span className="wing-social-web-stance">{l.stance}</span>
                            </li>
                        ))}
                    </ul>
                </div>
            ))}
        </div>
    );
}
