import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import GhostButton from '../ui/GhostButton';
import { EtRow, EtRowItem, EtRowList } from '../ui/EtRow';
import { Icons } from '../ui/Icons';

const HARD_RULE_MAX = 300;

function newDraftRow() {
    return { _clientId: `draft-${Date.now()}-${Math.random().toString(36).slice(2, 7)}`, rule_text: '' };
}

export default function LibraryRulesSection({
    apiBase,
    title = 'Rules',
    description = '',
    scope,
    scopeKey,
    worldId = '',
}) {
    const base = useMemo(() => String(apiBase || '').replace(/\/$/, ''), [apiBase]);
    const [scopeId, setScopeId] = useState(null);
    const [rules, setRules] = useState([]);
    const [drafts, setDrafts] = useState([]);
    const savedTextRef = useRef(new Map());

    const loadRules = useCallback(async () => {
        const k = String(scopeKey || '').trim();
        if (!k || !scope) {
            setScopeId(null);
            setRules([]);
            savedTextRef.current = new Map();
            return;
        }
        const qs =
            scope === 'world'
                ? `scope=world&slug=${encodeURIComponent(k)}&world_id=${encodeURIComponent(String(worldId || k).trim())}`
                : `scope=character&name=${encodeURIComponent(k)}&world_id=${encodeURIComponent(String(worldId || 'standalone').trim())}`;
        const lr = await fetch(`${base}/api/rules/lookup?${qs}`);
        const jd = await lr.json().catch(() => ({}));
        if (jd.error) {
            setScopeId(null);
            setRules([]);
            savedTextRef.current = new Map();
            return;
        }
        const sid = jd.scope_id;
        setScopeId(sid ?? null);
        if (sid == null || sid === undefined) {
            setRules([]);
            savedTextRef.current = new Map();
            return;
        }
        const rr = await fetch(`${base}/api/rules/${scope}/${sid}`);
        const d2 = await rr.json().catch(() => ({}));
        const list = Array.isArray(d2.rules) ? d2.rules : [];
        setRules(list);
        const map = new Map();
        for (const r of list) {
            map.set(r.id, String(r.rule_text || ''));
        }
        savedTextRef.current = map;
    }, [base, scope, scopeKey, worldId]);

    useEffect(() => {
        let cancel = false;
        setDrafts([]);
        (async () => {
            try {
                await loadRules();
            } catch {
                if (!cancel) {
                    setRules([]);
                    setScopeId(null);
                }
            }
        })();
        return () => {
            cancel = true;
        };
    }, [loadRules]);

    const createRule = async (text) => {
        if (scopeId == null) return false;
        try {
            const res = await fetch(`${base}/api/rules`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ scope, scope_id: scopeId, rule_text: text }),
            });
            const j = await res.json().catch(() => ({}));
            if (!res.ok || j.error) {
                window.alert(j.error || `Could not add rule (${res.status})`);
                return false;
            }
            return true;
        } catch {
            window.alert('Could not add rule');
            return false;
        }
    };

    const updateRule = async (id, text) => {
        try {
            const res = await fetch(`${base}/api/rules/${id}`, {
                method: 'PUT',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ rule_text: text }),
            });
            const j = await res.json().catch(() => ({}));
            if (!res.ok || j.error) {
                window.alert(j.error || 'Update failed');
                return false;
            }
            savedTextRef.current.set(id, text);
            return true;
        } catch {
            window.alert('Update failed');
            return false;
        }
    };

    const revertSavedRow = (id) => {
        if (!savedTextRef.current.has(id)) {
            void loadRules();
            return;
        }
        const saved = savedTextRef.current.get(id);
        setRules((prev) => prev.map((r) => (r.id === id ? { ...r, rule_text: saved } : r)));
    };

    const softDelete = async (id) => {
        try {
            const res = await fetch(`${base}/api/rules/${id}`, { method: 'DELETE' });
            const j = await res.json().catch(() => ({}));
            if (!res.ok || j.error || j.status === 'error') {
                window.alert(j.error || j.detail || `Could not remove rule (${res.status})`);
                return;
            }
            await loadRules();
        } catch {
            window.alert('Could not remove rule');
        }
    };

    const commitSavedRow = async (id, text) => {
        const t = text.trim();
        if (!t || t.length > HARD_RULE_MAX) return;
        if (savedTextRef.current.get(id) === t) return;
        const ok = await updateRule(id, t);
        if (ok) {
            setRules((prev) => prev.map((r) => (r.id === id ? { ...r, rule_text: t } : r)));
        } else {
            revertSavedRow(id);
        }
    };

    const commitDraftRow = async (clientId, text) => {
        const t = text.trim();
        if (!t || t.length > HARD_RULE_MAX) return;
        const ok = await createRule(t);
        if (!ok) {
            setDrafts((prev) => prev.map((d) => (
                d._clientId === clientId ? { ...d, rule_text: '' } : d
            )));
            return;
        }
        setDrafts((prev) => prev.filter((d) => d._clientId !== clientId));
        await loadRules();
    };

    if (!String(scopeKey || '').trim()) return null;

    const head = String(title || '').trim();
    const desc = String(description || '').trim();

    return (
        <div className="et-library-rules">
            {head ? <div className="et-library-rules__head">{head}</div> : null}
            {desc ? <p className="et-library-rules__desc">{desc}</p> : null}
            {scopeId == null ? (
                <p className="wing-muted et-library-rules__hint">
                    Could not open rules. Check the name.
                </p>
            ) : (
                <>
                    <EtRowList className="et-library-rules__list">
                        {rules.map((r) => (
                            <EtRowItem key={r.id}>
                                <EtRow
                                    className="et-row--relationship et-row--flush"
                                    actions={(
                                        <GhostButton
                                            type="button"
                                            className="et-icon-action et-icon-action--remove"
                                            onClick={() => softDelete(r.id)}
                                            title="Remove rule"
                                            aria-label="Remove rule"
                                        >
                                            <Icons.Trash aria-hidden />
                                        </GhostButton>
                                    )}
                                >
                                    <div className="et-library-rules__field">
                                        <textarea
                                            className="wing-search et-library-rules__edit"
                                            value={r.rule_text || ''}
                                            maxLength={HARD_RULE_MAX}
                                            rows={2}
                                            onChange={(e) => {
                                                const v = e.target.value;
                                                setRules((prev) => prev.map((row) => (
                                                    row.id === r.id ? { ...row, rule_text: v } : row
                                                )));
                                            }}
                                            onBlur={(e) => void commitSavedRow(r.id, e.target.value)}
                                            placeholder="Characters cannot fly unless a technique grants flight."
                                        />
                                        <span className="et-library-rules__counter">
                                            {String(r.rule_text || '').length}/{HARD_RULE_MAX}
                                        </span>
                                    </div>
                                </EtRow>
                            </EtRowItem>
                        ))}
                        {drafts.map((d) => (
                            <EtRowItem key={d._clientId}>
                                <EtRow
                                    className="et-row--relationship et-row--flush"
                                    actions={(
                                        <GhostButton
                                            type="button"
                                            className="et-icon-action et-icon-action--remove"
                                            onClick={() => setDrafts((prev) => prev.filter((x) => x._clientId !== d._clientId))}
                                            title="Remove rule"
                                            aria-label="Remove rule"
                                        >
                                            <Icons.Trash aria-hidden />
                                        </GhostButton>
                                    )}
                                >
                                    <div className="et-library-rules__field">
                                        <textarea
                                            className="wing-search et-library-rules__edit"
                                            value={d.rule_text || ''}
                                            maxLength={HARD_RULE_MAX}
                                            rows={2}
                                            onChange={(e) => {
                                                const v = e.target.value;
                                                setDrafts((prev) => prev.map((row) => (
                                                    row._clientId === d._clientId ? { ...row, rule_text: v } : row
                                                )));
                                            }}
                                            onBlur={(e) => void commitDraftRow(d._clientId, e.target.value)}
                                            placeholder="Characters cannot fly unless a technique grants flight."
                                        />
                                        <span className="et-library-rules__counter">
                                            {String(d.rule_text || '').length}/{HARD_RULE_MAX}
                                        </span>
                                    </div>
                                </EtRow>
                            </EtRowItem>
                        ))}
                    </EtRowList>
                    <GhostButton
                        type="button"
                        className="et-icon-action"
                        onClick={() => setDrafts((prev) => [...prev, newDraftRow()])}
                        disabled={scopeId == null}
                        title="Add rule"
                        aria-label="Add rule"
                    >
                        <Icons.Plus aria-hidden />
                    </GhostButton>
                </>
            )}
        </div>
    );
}
