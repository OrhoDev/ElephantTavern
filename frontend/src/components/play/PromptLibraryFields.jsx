import { useCallback, useEffect, useRef, useState } from 'react';
import { Question } from '@phosphor-icons/react';
import { useNotifications } from '../../context/NotificationContext';
import GhostButton from '../ui/GhostButton';

const PROMPT_TOKEN_RE = /<\/?[A-Za-z_][\w:.-]*(?:\s[^<>]*)?>|\{user_character\}/g;

function promptTokens(text) {
    return [...String(text || '').matchAll(PROMPT_TOKEN_RE)].map((match) => match[0]);
}

function acceptPromptEdit(previous, next) {
    const before = promptTokens(previous);
    const after = promptTokens(next);
    if (before.length !== after.length) return previous;
    for (let i = 0; i < before.length; i += 1) {
        if (before[i] !== after[i]) return previous;
    }
    return next;
}

function promptSegments(text) {
    const source = String(text || '');
    const parts = [];
    const re = new RegExp(PROMPT_TOKEN_RE.source, 'g');
    let last = 0;
    let match = re.exec(source);
    while (match) {
        if (match.index > last) {
            parts.push({ kind: 'text', value: source.slice(last, match.index) });
        }
        parts.push({ kind: 'token', value: match[0] });
        last = match.index + match[0].length;
        match = re.exec(source);
    }
    if (last < source.length || parts.length === 0) {
        parts.push({ kind: 'text', value: source.slice(last) });
    }
    return parts;
}

export default function PromptLibraryFields({ apiBase = '', onGuide = null }) {
    const base = (apiBase || '').replace(/\/$/, '');
    const { notify } = useNotifications();
    const [sections, setSections] = useState(null);
    const [selectedId, setSelectedId] = useState('kernel');
    const [draft, setDraft] = useState('');
    const selectedRef = useRef(selectedId);
    const draftRef = useRef('');
    const highlightRef = useRef(null);
    const persistRef = useRef(null);
    selectedRef.current = selectedId;
    draftRef.current = draft;

    const selected = (sections || []).find((row) => row.id === selectedId) || null;

    useEffect(() => {
        let cancel = false;
        fetch(`${base}/api/settings/prompt_overrides`)
            .then((response) => {
                if (!response.ok) throw new Error('Could not load prompts');
                return response.json();
            })
            .then((data) => {
                if (cancel) return;
                const rows = Array.isArray(data?.sections) ? data.sections : [];
                setSections(rows);
                const first = rows[0]?.id || 'kernel';
                setSelectedId(first);
                setDraft(rows.find((row) => row.id === first)?.text || '');
            })
            .catch((err) => {
                if (!cancel) notify(err.message || 'Could not load prompts', 'error');
            });
        return () => {
            cancel = true;
        };
    }, [base, notify]);

    const persist = useCallback(async (id, text) => {
        const row = (sections || []).find((item) => item.id === id);
        if (!row || text === (row.text || '')) return;
        const response = await fetch(`${base}/api/settings/prompt_overrides`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ section: id, text }),
        });
        const data = await response.json().catch(() => ({}));
        if (!response.ok) throw new Error(data.error || 'Could not save prompt');
        const rows = Array.isArray(data?.sections) ? data.sections : [];
        setSections(rows);
        if (selectedRef.current === id) {
            setDraft(rows.find((item) => item.id === id)?.text || '');
        }
    }, [base, sections]);
    persistRef.current = persist;

    useEffect(() => () => {
        persistRef.current?.(selectedRef.current, draftRef.current);
    }, []);

    const choose = (id) => {
        if (id === selectedId) return;
        const row = (sections || []).find((item) => item.id === id);
        setSelectedId(id);
        setDraft(row?.text || '');
    };

    const reset = async () => {
        if (!selected?.customized) return;
        const response = await fetch(`${base}/api/settings/prompt_overrides`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ section: selectedId, reset: true }),
        });
        const data = await response.json().catch(() => ({}));
        if (!response.ok) throw new Error(data.error || 'Could not reset prompt');
        const rows = Array.isArray(data?.sections) ? data.sections : [];
        setSections(rows);
        setDraft(rows.find((item) => item.id === selectedId)?.text || '');
    };

    if (!sections || !selected) return null;

    let lastGroup = '';
    const list = [];
    for (const row of sections) {
        if (row.group !== lastGroup) {
            lastGroup = row.group;
            list.push(
                <div key={`group-${row.group_id || row.group}`} className="et-ms-prompts__group">
                    {row.group}
                </div>,
            );
        }
        list.push(
            <button
                key={row.id}
                type="button"
                className={`et-ms-prompts__item${row.id === selectedId ? ' is-selected' : ''}`}
                aria-current={row.id === selectedId ? 'true' : undefined}
                onClick={() => choose(row.id)}
            >
                {row.label}
            </button>,
        );
    }

    return (
        <div className="et-ms-prompts__layout" data-et-tour="settings-prompts">
            <div className="et-ms-prompts__list" role="listbox" aria-label="Prompts">
                {list}
            </div>
            <div className="et-ms-prompts__editor">
                <div className="et-ms-prompts__doc">
                    <div className="et-ms-prompts__doc-edit">
                        <div ref={highlightRef} className="et-ms-prompts__highlight" aria-hidden="true">
                            {promptSegments(draft).map((part, index) => (
                                part.kind === 'token'
                                    ? <span key={`${part.value}-${index}`} className="et-ms-prompts__token">{part.value}</span>
                                    : <span key={`t-${index}`}>{part.value}</span>
                            ))}
                        </div>
                        <textarea
                            className="et-ms-prompts__text"
                            value={draft}
                            spellCheck={false}
                            aria-label={selected.label}
                            onScroll={(event) => {
                                const mirror = highlightRef.current;
                                if (!mirror) return;
                                mirror.scrollTop = event.target.scrollTop;
                                mirror.scrollLeft = event.target.scrollLeft;
                            }}
                            onChange={(event) => {
                                const next = acceptPromptEdit(draft, event.target.value);
                                if (next !== event.target.value) {
                                    event.target.value = draft;
                                    return;
                                }
                                setDraft(next);
                            }}
                            onBlur={(event) => {
                                persist(selectedId, event.target.value).catch((err) => {
                                    notify(err.message || 'Could not save prompt', 'error');
                                });
                            }}
                        />
                    </div>
                    {selected.format_tail ? (
                        <div className="et-ms-prompts__tail">{selected.format_tail}</div>
                    ) : null}
                    <div className="et-ms-prompts__corner">
                        {selected.customized ? (
                            <GhostButton
                                type="button"
                                className="et-btn--sm"
                                onMouseDown={(event) => event.preventDefault()}
                                onClick={() => {
                                    reset().catch((err) => {
                                        notify(err.message || 'Could not reset prompt', 'error');
                                    });
                                }}
                            >
                                Reset
                            </GhostButton>
                        ) : null}
                        {typeof onGuide === 'function' ? (
                            <GhostButton
                                type="button"
                                className="et-ms-prompts__guide"
                                aria-label="Prompt guide"
                                title="Prompt guide"
                                onClick={onGuide}
                            >
                                <Question size={22} aria-hidden />
                            </GhostButton>
                        ) : null}
                    </div>
                </div>
            </div>
        </div>
    );
}
