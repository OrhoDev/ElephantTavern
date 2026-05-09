import { useCallback, useEffect, useState } from 'react';
import GhostButton from '../ui/GhostButton';

/**
 * Read-only collapsed list of HARD RULES for the live session (Engine drawer footer).
 * Row click opens the left “Hard rules” tab for editing.
 */
export default function EngineActiveRules({ apiBase, rightWingOpen, onOpenRulesEditor }) {
    const base = String(apiBase || '').replace(/\/$/, '');
    const [expanded, setExpanded] = useState(false);
    const [rules, setRules] = useState([]);
    const [loading, setLoading] = useState(false);

    const load = useCallback(async () => {
        setLoading(true);
        try {
            const r = await fetch(`${base}/api/rules/session-active`);
            const d = await r.json().catch(() => ({}));
            setRules(Array.isArray(d.rules) ? d.rules : []);
        } catch {
            setRules([]);
        } finally {
            setLoading(false);
        }
    }, [base]);

    useEffect(() => {
        if (!rightWingOpen) return;
        void load();
    }, [rightWingOpen, load]);

    const handleRowClick = (row) => {
        if (typeof onOpenRulesEditor !== 'function') return;
        onOpenRulesEditor({
            scope_label: row.scope_label,
            entity_name: row.entity_name,
            rule_text: row.rule_text,
            id: row.id,
        });
    };

    const count = rules.length;

    return (
        <footer className="et-engine-active-rules">
            <GhostButton
                type="button"
                className="et-engine-active-rules__collapse-head"
                onClick={() => setExpanded((e) => !e)}
                aria-expanded={expanded}
            >
                <span className="et-engine-active-rules__title">ACTIVE RULES</span>
                <span className="et-engine-active-rules__count">{count}</span>
                <span className="et-engine-active-rules__chev">{expanded ? '▼' : '▶'}</span>
                <span className="et-engine-active-rules__expand-hint">{expanded ? 'collapse' : 'expand'}</span>
            </GhostButton>
            {expanded ? (
                <div className="et-engine-active-rules__body">
                    {loading ? <p className="wing-muted">Loading…</p> : null}
                    {!loading && rules.length === 0 ? <p className="wing-muted">No active hard rules.</p> : null}
                    <ul className="et-engine-active-rules__list">
                        {rules.map((r) => (
                            <li key={`${r.scope_label}-${r.id}`}>
                                <GhostButton
                                    type="button"
                                    className="et-engine-active-rules__row"
                                    onClick={() => handleRowClick(r)}
                                    title="Edit in Hard rules drawer"
                                >
                                    <span className="et-engine-active-rules__meta">
                                        <span className="et-engine-active-rules__badge">{r.scope_label}</span>
                                        <span className="et-engine-active-rules__name">{r.entity_name || '?'}</span>
                                    </span>
                                    <span className="et-engine-active-rules__text">{r.rule_text}</span>
                                </GhostButton>
                            </li>
                        ))}
                    </ul>
                </div>
            ) : null}
        </footer>
    );
}
