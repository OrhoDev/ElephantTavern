import { useCallback, useEffect, useMemo, useState } from 'react';
import GhostButton from '../ui/GhostButton';
import PrimaryButton from '../ui/PrimaryButton';
import { Icons } from '../ui/Icons';

/** Inline HARD RULES editor for a world slug or character display name (resolves via /api/rules/lookup). */
export default function LibraryRulesSection({ apiBase, title = 'Rules', scope, scopeKey }) {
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
                ? `scope=world&slug=${encodeURIComponent(k)}`
                : `scope=character&name=${encodeURIComponent(k)}`;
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
    }, [base, scope, scopeKey]);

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

    return (
        <div className="et-library-rules">
            <div className="et-library-rules__head">{title}</div>
            <div className="et-library-rules__hr" />
            {scopeId == null ? (
                <p className="wing-muted et-library-rules__hint">
                    Hard rules for “{String(scopeKey)}” are not in memory yet.
                    {scope === 'character'
                        ? ' Start a session with this character in the roster, or save them in Studio.'
                        : ' Start a session in this world, or save the world in Studio.'}
                </p>
            ) : (
                <>
                    <ul className="et-library-rules__list">
                        {rules.map((r) =>
                            editingId === r.id ? (
                                <li key={r.id} className="et-library-rules__row">
                                    <textarea
                                        className="et-library-rules__edit"
                                        value={editText}
                                        maxLength={300}
                                        onChange={(e) => setEditText(e.target.value)}
                                        rows={2}
                                    />
                                    <span className="et-library-rules__counter">{editText.length}/300</span>
                                    <div className="et-library-rules__actions">
                                        <GhostButton type="button" onClick={() => setEditingId(null)}>
                                            Cancel
                                        </GhostButton>
                                        <PrimaryButton type="button" onClick={() => saveEdit(r.id)}>
                                            Save
                                        </PrimaryButton>
                                    </div>
                                </li>
                            ) : (
                                <li key={r.id} className="et-library-rules__row et-library-rules__row--readonly">
                                    <span className="et-library-rules__text">{r.rule_text}</span>
                                    <div className="et-library-rules__row-actions">
                                        <GhostButton
                                            type="button"
                                            className="et-library-rules__icon-btn et-btn--icon"
                                            onClick={() => {
                                                setEditingId(r.id);
                                                setEditText(r.rule_text || '');
                                            }}
                                            title="Edit"
                                            aria-label="Edit rule"
                                        >
                                            <Icons.Edit className="w-3.5 h-3.5" aria-hidden />
                                        </GhostButton>
                                        <GhostButton
                                            type="button"
                                            className="et-library-rules__icon-btn"
                                            onClick={() => softDelete(r.id)}
                                            title="Remove rule"
                                            aria-label="Remove rule"
                                        >
                                            ×
                                        </GhostButton>
                                    </div>
                                </li>
                            ),
                        )}
                    </ul>
                    <div className="et-library-rules__hr" />
                    <div className="et-library-rules__add">
                        <textarea
                            className="et-library-rules__draft"
                            placeholder="Add declarative constraint…"
                            value={draft}
                            maxLength={300}
                            onChange={(e) => setDraft(e.target.value)}
                            rows={2}
                        />
                        <span className="et-library-rules__counter">{draft.length}/300</span>
                        <PrimaryButton type="button" disabled={!draft.trim()} onClick={addRule}>
                            + Add rule
                        </PrimaryButton>
                    </div>
                </>
            )}
        </div>
    );
}
