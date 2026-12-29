import { useEffect, useState } from 'react';
import { useNotifications } from '../../context/NotificationContext';
import { describeApiError, errorFromResponseBody } from '../../utils/apiError';
import { API_BASE } from '../../utils/apiBase';

const turnLabel = (n) => (n != null ? `Turn ${n}` : 'Earlier');

/**
 * What the narrator was reminded of for one reply, with a way to fix it.
 * The log keeps the text as it was sent. The server says how each memory stands now,
 * and leaves out any that this chat no longer owns: those are shown without buttons.
 */
export default function RememberedList({ facts = [], scenes = [] }) {
    const { notify } = useNotifications();
    const [state, setState] = useState({ notes: {}, scenes: {} });
    const [editing, setEditing] = useState(null);
    const [draft, setDraft] = useState('');
    const [busy, setBusy] = useState(false);
    const [changes, setChanges] = useState(0);

    const noteIds = facts.map((f) => f.note_id).filter(Boolean).join(',');
    const sceneIds = scenes.map((s) => s.id).filter(Boolean).join(',');

    useEffect(() => {
        let current = true;
        const show = (data) => {
            if (current) setState({ notes: data?.notes || {}, scenes: data?.scenes || {} });
        };
        if (noteIds || sceneIds) {
            fetch(`${API_BASE}/api/memory/remembered?notes=${noteIds}&scenes=${sceneIds}`)
                .then((res) => (res.ok ? res.json() : null))
                .then(show, () => show(null));
        }
        return () => { current = false; };
    }, [noteIds, sceneIds, changes]);

    const send = async (path, body) => {
        setBusy(true);
        try {
            const res = await fetch(`${API_BASE}/api/memory/${path}`, {
                method: 'PUT',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify(body),
            });
            if (res.ok) {
                setEditing(null);
                setChanges((n) => n + 1);
            } else {
                const data = await res.json().catch(() => ({}));
                notify(errorFromResponseBody(data, res.status) || 'Could not change that memory.', 'error');
            }
        } catch (err) {
            notify(describeApiError(err, 'Could not change that memory.'), 'error');
        }
        setBusy(false);
    };

    const action = (label, onClick, disabled = busy) => (
        <button type="button" className="diag-snippet__more" onClick={onClick} disabled={disabled}>{label}</button>
    );

    return (
        <>
            {facts.map((fact) => {
                const now = state.notes[fact.note_id];
                const forgotten = Boolean(now && !now.text);
                const open = editing === fact.note_id;
                return (
                    <div key={`fact-${fact.note_id}`} className="diag-snippet">
                        <div className="diag-snippet__head">
                            <strong className="diag-snippet__title">{turnLabel(fact.turn_number)}</strong>
                            {forgotten ? <span className="diag-snippet__meta">Forgotten</span> : null}
                            {now?.edited && now.text ? <span className="diag-snippet__meta">Corrected by you</span> : null}
                        </div>
                        {open ? (
                            <textarea
                                className="et-memory-fix"
                                rows={3}
                                maxLength={300}
                                value={draft}
                                onChange={(e) => setDraft(e.target.value)}
                                aria-label="Corrected memory"
                            />
                        ) : (
                            <p className={`diag-snippet__body${forgotten ? ' is-forgotten' : ''}`}>{now?.text || fact.text}</p>
                        )}
                        {now ? (
                            <div className="et-memory-actions">
                                {open ? (
                                    <>
                                        {action('Save', () => send(`notes/${fact.note_id}`, { text: draft.trim() }), busy || !draft.trim())}
                                        {action('Cancel', () => setEditing(null))}
                                    </>
                                ) : (
                                    <>
                                        {action(forgotten ? 'Write it again' : 'Correct', () => {
                                            setDraft(now.text || fact.text);
                                            setEditing(fact.note_id);
                                        })}
                                        {forgotten ? null : action('Forget', () => send(`notes/${fact.note_id}`, { text: '' }))}
                                    </>
                                )}
                            </div>
                        ) : null}
                    </div>
                );
            })}
            {scenes.map((scene, idx) => {
                const now = state.scenes[scene.id];
                return (
                    <div key={`scene-${scene.id || idx}`} className="diag-snippet">
                        <div className="diag-snippet__head">
                            <strong className="diag-snippet__title">{turnLabel(scene.turn_number)}</strong>
                            <span className="diag-snippet__meta">{now?.forgotten ? 'Scene, forgotten' : 'Scene'}</span>
                        </div>
                        <p className={`diag-snippet__body${now?.forgotten ? ' is-forgotten' : ''}`}>{scene.snippet || ''}</p>
                        {now ? (
                            <div className="et-memory-actions">
                                {action(
                                    now.forgotten ? 'Remember it again' : 'Forget this scene',
                                    () => send(`scenes/${scene.id}`, { forgotten: !now.forgotten }),
                                )}
                            </div>
                        ) : null}
                    </div>
                );
            })}
        </>
    );
}
