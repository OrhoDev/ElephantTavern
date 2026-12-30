import { useRef, useState } from 'react';
import GhostButton from '../ui/GhostButton';
import PrimaryButton from '../ui/PrimaryButton';
import { API_BASE } from '../../utils/apiBase';
import { describeApiError, errorFromResponseBody } from '../../utils/apiError';

/** A question about the story, outside the story. The answers live only in this panel. */
export default function AskNarrator({ onClose, onTell }) {
    const [question, setQuestion] = useState('');
    const [rows, setRows] = useState([]);
    const [busy, setBusy] = useState(false);
    const [error, setError] = useState('');
    const inputRef = useRef(null);

    const ask = async (event) => {
        event.preventDefault();
        const text = question.trim();
        if (!text || busy) return;
        setBusy(true);
        setError('');
        try {
            const r = await fetch(`${API_BASE}/api/turn/ask`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ question: text, earlier: rows.slice(-3) }),
            });
            const data = await r.json().catch(() => ({}));
            if (!r.ok) throw new Error(errorFromResponseBody(data, r.status));
            setRows((prev) => [...prev, { question: text, answer: data.answer }]);
            setQuestion('');
        } catch (e) {
            setError(describeApiError(e, 'No answer this time.'));
        } finally {
            setBusy(false);
            inputRef.current?.focus();
        }
    };

    return (
        <section className="et-ask" aria-label="Ask the narrator" onKeyDown={(e) => { if (e.key === 'Escape') onClose(); }}>
            <div className="et-ask__head">
                <span className="et-ask__title">Ask the narrator</span>
                <GhostButton type="button" className="et-btn--sm" onClick={onClose}>Close</GhostButton>
            </div>
            <div className="et-ask__rows" aria-live="polite">
                {rows.length ? rows.map((row, i) => (
                    <div key={`${i}-${row.question}`} className="et-ask__row">
                        <p className="et-ask__q">{row.question}</p>
                        <p className="et-ask__a">{row.answer}</p>
                        <GhostButton type="button" className="et-btn--sm" onClick={() => onTell(row.answer)}>
                            Tell the story this
                        </GhostButton>
                    </div>
                )) : (
                    <p className="et-ask__hint">
                        Who was that again? What did I promise? No turn passes, nothing is saved, and the narrator only
                        knows what your character has seen.
                    </p>
                )}
                {busy ? <p className="et-ask__hint" role="status">Thinking…</p> : null}
                {error ? <p className="et-ask__error" role="alert">{error}</p> : null}
            </div>
            <form className="et-ask__form" onSubmit={ask}>
                <input
                    ref={inputRef}
                    type="text"
                    className="et-redo-note__input"
                    value={question}
                    maxLength={600}
                    autoFocus
                    aria-label="Your question"
                    placeholder="Your question"
                    onChange={(e) => setQuestion(e.target.value)}
                />
                <PrimaryButton type="submit" className="et-btn--sm" disabled={busy || !question.trim()}>Ask</PrimaryButton>
            </form>
        </section>
    );
}
