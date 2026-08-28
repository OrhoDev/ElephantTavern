import { useCallback, useEffect, useMemo, useState } from 'react';
import GhostButton from '../ui/GhostButton';
import { EtRow, EtRowItem, EtRowList } from '../ui/EtRow';
import { Icons } from '../ui/Icons';

export default function LibraryRulesSection({
    apiBase,
    title = 'Rules',
    scope,
    scopeKey,
    worldId = '',
}) {
    const base = useMemo(() => String(apiBase || '').replace(/\/$/, ''), [apiBase]);
    const [scopeId, setScopeId] = useState(null);
    const [rules, setRules] = useState([]);
    const [draft, setDraft] = useState('');
    const [editingId, setEditingId] = useState(null);
    const [editText, setEditText] = useState('');

    const loadRules = useCallback(async () => {
        const k = String(scopeKey || '').trim();
        if (!k || !scope) {
            setScopeId(null);
            setRules([]);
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
            return;
        }
        const sid = jd.scope_id;
        setScopeId(sid ?? null);
        if (sid == null || sid === undefined) {
            setRules([]);
            return;
        }
        const rr = await fetch(`${base}/api/rules/${scope}/${sid}`);
        const d2 = await rr.json().catch(() => ({}));
        setRules(Array.isArray(d2.rules) ? d2.rules : []);
    }, [base, scope, scopeKey, worldId]);

    useEffect(() => {
        let cancel = false;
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

    const addRule = async () => {
        const t = draft.trim();
        if (!t || scopeId == null) return;
        if (t.length > 300) return;
        const res = await fetch(`${base}/api/rules`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ scope, scope_id: scopeId, rule_text: t }),
        });
        const j = await res.json().catch(() => ({}));
        if (!res.ok || j.error) {
            window.alert(j.error || `Could not add rule (${res.status})`);
            return;
        }
        setDraft('');
        loadRules();
    };

    const saveEdit = async (id) => {
        const t = editText.trim();
        if (!t || t.length > 300) return;
        const res = await fetch(`${base}/api/rules/${id}`, {
            method: 'PUT',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ rule_text: t }),
        });
        const j = await res.json().catch(() => ({}));
        if (!res.ok || j.error) {
            window.alert(j.error || 'Update failed');
            return;
        }
        setEditingId(null);
        loadRules();
    };

    const softDelete = async (id) => {
        await fetch(`${base}/api/rules/${id}`, { method: 'DELETE' });
        loadRules();
    };

    if (!String(scopeKey || '').trim()) return null;

    const head = String(title || '').trim();

    return (
        <div className="et-library-rules">
            {head ? <div className="et-library-rules__head">{head}</div> : null}
            {scopeId == null ? (
                <p className="wing-muted et-library-rules__hint">
                    Could not open rules. Check the name.
                </p>
            ) : (
                <>
                    {rules.length ? (
                    <EtRowList className="et-library-rules__list">
                        {rules.map((r) =>
                            editingId === r.id ? (
                                <EtRowItem key={r.id}>
                                    <EtRow
                                        className="et-row--relationship"
                                        actions={(
                                            <>
                                                <GhostButton
                                                    type="button"
                                                    className="et-icon-action"
                                                    onClick={() => setEditingId(null)}
                                                    title="Cancel edit"
                                                    aria-label="Cancel edit"
                                                >
                                                    <Icons.X aria-hidden />
                                                </GhostButton>
                                                <GhostButton
                                                    type="button"
                                                    className="et-icon-action"
                                                    onClick={() => saveEdit(r.id)}
                                                    title="Save rule"
                                                    aria-label="Save rule"
                                                >
                                                    <Icons.Check aria-hidden />
                                                </GhostButton>
                                            </>
                                        )}
                                    >
                                        <textarea
                                            className="et-library-rules__edit"
                                            value={editText}
                                            maxLength={300}
                                            onChange={(e) => setEditText(e.target.value)}
                                            rows={2}
                                        />
                                        <span className="et-library-rules__counter">{editText.length}/300</span>
                                    </EtRow>
                                </EtRowItem>
                            ) : (
                                <EtRowItem key={r.id}>
                                    <EtRow
                                        actions={(
                                            <>
                                                <GhostButton
                                                    type="button"
                                                    className="et-icon-action"
                                                    onClick={() => {
                                                        setEditingId(r.id);
                                                        setEditText(r.rule_text || '');
                                                    }}
                                                    title="Edit rule"
                                                    aria-label="Edit rule"
                                                >
                                                    <Icons.Edit aria-hidden />
                                                </GhostButton>
                                                <GhostButton
                                                    type="button"
                                                    className="et-icon-action et-icon-action--remove"
                                                    onClick={() => softDelete(r.id)}
                                                    title="Remove rule"
                                                    aria-label="Remove rule"
                                                >
                                                    <Icons.Trash aria-hidden />
                                                </GhostButton>
                                            </>
                                        )}
                                    >
                                        <span className="et-row__title et-library-rules__text">{r.rule_text}</span>
                                    </EtRow>
                                </EtRowItem>
                            ),
                        )}
                    </EtRowList>
                    ) : null}
                    <div className="et-library-rules__add">
                        <textarea
                            className="et-library-rules__draft"
                            placeholder="Add a rule…"
                            value={draft}
                            maxLength={300}
                            onChange={(e) => setDraft(e.target.value)}
                            rows={2}
                        />
                        <span className="et-library-rules__counter">{draft.length}/300</span>
                        <GhostButton
                            type="button"
                            className="et-icon-action"
                            disabled={!draft.trim()}
                            onClick={addRule}
                            title="Add rule"
                            aria-label="Add rule"
                        >
                            <Icons.Plus aria-hidden />
                        </GhostButton>
                    </div>
                </>
            )}
        </div>
    );
}
