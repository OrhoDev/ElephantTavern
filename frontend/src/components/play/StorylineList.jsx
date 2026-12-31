import { useEffect, useState } from 'react';
import { useNotifications } from '../../context/NotificationContext';
import { describeApiError, errorFromResponseBody } from '../../utils/apiError';
import { API_BASE } from '../../utils/apiBase';
import WingSection from './WingSection';

const URL = `${API_BASE}/api/session/storylines`;

/**
 * What is building up in this chat, with the same controls as `/storyline`. Quiet ones
 * come without a title: the player should not read ahead. `refreshKey` changes after every reply.
 */
export default function StorylineList({ refreshKey }) {
    const { notify } = useNotifications();
    const [data, setData] = useState(null);
    const [busy, setBusy] = useState(false);
    const [changes, setChanges] = useState(0);

    useEffect(() => {
        let current = true;
        fetch(URL)
            .then((res) => (res.ok ? res.json() : null))
            .then((next) => { if (current) setData(next); }, () => {});
        return () => { current = false; };
    }, [refreshKey, changes]);

    const send = async (what, words) => {
        setBusy(true);
        try {
            const res = await fetch(URL, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ what, words: String(words) }),
            });
            const answer = await res.json().catch(() => ({}));
            if (res.ok) notify(answer.said, 'success');
            else notify(errorFromResponseBody(answer, res.status) || 'Could not change that storyline.', 'error');
            setChanges((n) => n + 1);
        } catch (err) {
            notify(describeApiError(err, 'Could not change that storyline.'), 'error');
        }
        setBusy(false);
    };

    const lines = data?.storylines || [];
    const waiting = data?.waiting || [];
    if (!lines.length && !waiting.length) return null;

    const button = (text, what, words, title) => (
        <button key={what} type="button" className="diag-snippet__more" disabled={busy} title={title} onClick={() => send(what, words)}>
            {text}
        </button>
    );
    return (
        <WingSection title={`Storylines (${lines.length})`}>
            {lines.map((line) => (
                <div key={line.id} className="diag-snippet">
                    <div className="diag-snippet__head">
                        <strong className="diag-snippet__title">{line.title || (line.stage === 'Quiet' ? 'Something still too quiet to notice' : 'Something nobody has a name for')}</strong>
                        <span className="diag-snippet__meta">{line.status === 'paused' ? 'Paused' : line.stage}</span>
                    </div>
                    {line.signs ? <p className="diag-snippet__body">{line.signs}</p> : null}
                    {line.changing ? <p className="diag-snippet__body">What happened shows with the next reply.</p> : null}
                    {line.status === 'over' ? null : (
                        <div className="et-memory-actions">
                            {button('Push', 'push', line.n, 'Move it one stage further')}
                            {button('Calm', 'calm', line.n, 'Move it one stage back')}
                            {line.status === 'paused'
                                ? button('Resume', 'resume', line.n, 'Let it go on')
                                : button('Pause', 'pause', line.n, 'Keep it where it is')}
                            {button('End', 'end', line.n, 'Bring it to an end')}
                        </div>
                    )}
                </div>
            ))}
            {waiting.map((title) => (
                <div key={title} className="diag-snippet">
                    <div className="diag-snippet__head">
                        <strong className="diag-snippet__title">{title}</strong>
                        <span className="diag-snippet__meta">Not started</span>
                    </div>
                    <div className="et-memory-actions">{button('Start', 'start', title, 'Begin it now')}</div>
                </div>
            ))}
        </WingSection>
    );
}
