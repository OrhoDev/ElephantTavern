import { useCallback, useEffect, useRef, useState } from 'react';
import { Question } from '@phosphor-icons/react';
import { useNotifications } from '../../context/NotificationContext';
import GhostButton from '../ui/GhostButton';
import KnobFields from '../settings/KnobFields';
import TuningSetBar from '../settings/TuningSetBar';

// List entries that open numbers and switches instead of a text.
const KNOBS = 'knobs:';
const PROMPT_TOKEN_RE = /<\/?[A-Za-z_][\w:.-]*(?:\s[^<>]*)?>|\{[a-z_]+\}/g;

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
    const [data, setData] = useState(null);
    const [selectedId, setSelectedId] = useState('kernel');
    const [draft, setDraft] = useState('');
    const [original, setOriginal] = useState(false);
    const draftRef = useRef('');
    const highlightRef = useRef(null);
    const persistRef = useRef(null);
    draftRef.current = draft;

    const sections = data?.sections || null;
    const group = selectedId.startsWith(KNOBS) ? selectedId.slice(KNOBS.length) : '';
    const selected = (sections || []).find((row) => row.id === selectedId) || null;

    const show = useCallback((next, id) => {
        const rows = next.sections || [];
        const row = rows.find((item) => item.id === id) || (id.startsWith(KNOBS) ? null : rows[0]);
        setData(next);
        setSelectedId(row ? row.id : id);
        setDraft(row?.text || '');
        setOriginal(false);
    }, []);

    const call = useCallback(async (path, body) => {
        const response = await fetch(`${base}/api/settings/${path}`, body === undefined ? undefined : {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(body),
        });
        const answer = await response.json().catch(() => ({}));
        if (!response.ok) throw new Error(answer.error || 'That did not work.');
        return answer;
    }, [base]);

    useEffect(() => {
        let cancel = false;
        call('prompt_overrides')
            .then((next) => { if (!cancel) show(next, 'kernel'); })
            .catch(() => { if (!cancel) notify('Could not load prompts', 'error'); });
        return () => { cancel = true; };
    }, [call, notify, show]);

    const failed = useCallback((err) => notify(err.message || 'That did not work.', 'error'), [notify]);

    /** Saves the open text when it changed. Gives the newest state, or null when saving failed. */
    const persist = useCallback(async () => {
        const text = draftRef.current;
        if (!data || !selected || text === selected.text) return data;
        try {
            const next = await call('prompt_overrides', { section: selected.id, text, set: data.set });
            setData(next);
            // A job never goes without instructions, so an emptied one comes back.
            if (draftRef.current === text) setDraft(next.sections.find((row) => row.id === selected.id)?.text || '');
            return next;
        } catch (err) {
            failed(err);
            return null;
        }
    }, [call, data, failed, selected]);
    persistRef.current = persist;
    useEffect(() => () => { void persistRef.current?.(); }, []);

    const choose = async (id) => {
        if (id === selectedId) return;
        const now = await persist();
        if (now) show(now, id);
    };

    const pickSet = async (set) => {
        if (!(await persist())) return;
        await call(`prompt_overrides?set=${encodeURIComponent(set)}`).then((next) => show(next, selectedId)).catch(failed);
    };

    const act = async (body) => {
        if (!(await persist())) return false;
        try {
            show(await call('tuning/sets', body), selectedId);
            return true;
        } catch (err) {
            failed(err);
            return false;
        }
    };

    const saveFile = async () => {
        if (!(await persist())) return;
        try {
            const set = await call(`tuning/file?set=${encodeURIComponent(data.set)}`);
            const url = URL.createObjectURL(new Blob([JSON.stringify(set, null, 2)], { type: 'application/json' }));
            const a = document.createElement('a');
            a.href = url;
            a.download = `${set.name.replace(/[^\p{L}\p{N} _-]/gu, '').trim() || 'tuning'}.tuning.json`;
            a.click();
            setTimeout(() => URL.revokeObjectURL(url), 1000);
        } catch (err) {
            failed(err);
        }
    };

    const loadFile = async (file) => {
        if (!(await persist())) return;
        try {
            if (file.size > 1_000_000) throw new Error('That file is too big.');
            let content;
            try { content = JSON.parse(await file.text()); } catch { throw new Error('That is not a tuning file from ElephantTavern.'); }
            const next = await call('tuning/sets', { action: 'load', content });
            show(next, selectedId);
            notify(next.left_out?.length
                ? `Loaded without: ${next.left_out.join(', ')}. Those were made for another version.`
                : 'Loaded as a new set.', next.left_out?.length ? 'warning' : 'success');
        } catch (err) {
            failed(err);
        }
    };

    const turn = (knob, value) => {
        call('prompt_overrides', { knob, value, set: data.set }).then(setData).catch(failed);
    };

    const reset = () => call('prompt_overrides', { section: selectedId, reset: true, set: data.set }).then((next) => show(next, selectedId));

    if (!sections || (!selected && !group)) return null;

    const knobGroups = [...new Set(data.knobs.map((row) => row.group))];
    let lastGroup = '';
    const list = [
        <div key="knobs" className="et-ms-prompts__group">Numbers and switches</div>,
        ...knobGroups.map((name) => (
            <button
                key={KNOBS + name}
                type="button"
                className={`et-ms-prompts__item${group === name ? ' is-selected' : ''}`}
                aria-current={group === name ? 'true' : undefined}
                onClick={() => void choose(KNOBS + name)}
            >
                {name}
                {data.knobs.some((row) => row.group === name && row.customized) ? <span className="et-ms-prompts__mark" title="Changed" /> : null}
            </button>
        )),
    ];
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
                onClick={() => void choose(row.id)}
            >
                {row.label}
                {row.customized ? <span className="et-ms-prompts__mark" title="Changed" /> : null}
            </button>,
        );
    }

    return (
        <>
        <TuningSetBar apiBase={base} data={data} onPick={(set) => void pickSet(set)} act={act} onSave={() => void saveFile()} onLoad={loadFile} />
        <div className="et-ms-prompts__layout" data-et-tour="settings-prompts">
            <div className="et-ms-prompts__list" role="group" aria-label="Prompts and numbers">
                {list}
            </div>
            <div className="et-ms-prompts__editor">
                {group ? <KnobFields knobs={data.knobs.filter((row) => row.group === group)} onChange={turn} /> : (
                <>
                {selected.original_changed ? (
                    <p className="et-ms-prompts__note" role="status">
                        An update changed the original of this prompt. Yours still counts. Compare them with Show original.
                    </p>
                ) : null}
                <div className="et-ms-prompts__doc">
                    <div className="et-ms-prompts__doc-edit">
                        <div ref={highlightRef} className="et-ms-prompts__highlight" aria-hidden="true">
                            {promptSegments(original ? selected.shipped : draft).map((part, index) => (
                                part.kind === 'token'
                                    ? <span key={`${part.value}-${index}`} className="et-ms-prompts__token">{part.value}</span>
                                    : <span key={`t-${index}`}>{part.value}</span>
                            ))}
                        </div>
                        <textarea
                            className="et-ms-prompts__text"
                            value={original ? selected.shipped : draft}
                            readOnly={original}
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
                            onBlur={() => void persist()}
                        />
                    </div>
                    {selected.format_tail ? (
                        <div className="et-ms-prompts__tail">{selected.format_tail}</div>
                    ) : null}
                    <div className="et-ms-prompts__corner">
                        {selected.customized ? (
                            <>
                            <GhostButton type="button" className="et-btn--sm" aria-pressed={original} onClick={() => setOriginal(!original)}>
                                {original ? 'Show mine' : 'Show original'}
                            </GhostButton>
                            <GhostButton
                                type="button"
                                className="et-btn--sm"
                                onMouseDown={(event) => event.preventDefault()}
                                onClick={() => { reset().catch(failed); }}
                            >
                                Reset
                            </GhostButton>
                            </>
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
                </>
                )}
            </div>
        </div>
        </>
    );
}
