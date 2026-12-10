import { useCallback, useEffect, useState } from 'react';
import GhostButton from '../ui/GhostButton';
import { Icons } from '../ui/Icons';

export default function EngineActiveRules({ apiBase, rightWingOpen, onOpenRulesEditor }) {
    const base = String(apiBase || '').replace(/\/$/, '');
    const [expanded, setExpanded] = useState(false);
    const [rules, setRules] = useState([]);
    const [loading, setLoading] = useState(false);
    const [loadError, setLoadError] = useState('');

    const load = useCallback(async () => {
        setLoading(true);
        try {
            const r = await fetch(`${base}/api/rules/session-active`);
            const d = await r.json().catch(() => ({}));
            if (!r.ok) {
                setLoadError('Could not load rules.');
                return;
            }
            setLoadError('');
            setRules(Array.isArray(d.rules) ? d.rules : []);
        } catch {
            setLoadError('Could not load rules.');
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
                <span className="et-engine-active-rules__title">Active rules</span>
                <span className="et-engine-active-rules__count">{count}</span>
                <Icons.ChevronRight
                    className={`et-select-arrow et-engine-active-rules__chev ${expanded ? 'et-select-arrow--open' : ''}`}
                    aria-hidden
                />
            </GhostButton>
            {expanded ? (
                <div className="et-engine-active-rules__body">
                    {loading ? <p className="wing-muted">Loading…</p> : null}
                    {!loading && loadError ? (
                        <p className="wing-muted">
                            {loadError}{' '}
                            <GhostButton type="button" className="et-btn--sm" onClick={() => void load()}>
                                Retry
                            </GhostButton>
                        </p>
                    ) : null}
                    {!loading && !loadError && rules.length === 0 ? <p className="wing-muted">No hard rules.</p> : null}
                    <ul className="et-engine-active-rules__list">
                        {rules.map((r) => (
                            <li key={`${r.scope_label}-${r.id}`}>
                                <GhostButton
                                    type="button"
                                    className="et-engine-active-rules__row"
                                    onClick={() => handleRowClick(r)}
                                    title="Edit rule"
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
