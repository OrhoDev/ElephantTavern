import { useEffect, useState } from 'react';
import { describeApiError, errorFromResponseBody } from '../../utils/apiError';
import { API_BASE } from '../../utils/apiBase';
import RememberedList from './RememberedList';

/** One reply held against what this chat remembers. Mounted when the player asks. */
export default function ReplyCheck({ turnNo }) {
    const [result, setResult] = useState(null);
    const [error, setError] = useState('');

    useEffect(() => {
        let current = true;
        const fail = (message) => { if (current) setError(message); };
        fetch(`${API_BASE}/api/memory/check`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ turn: turnNo }),
        })
            .then(async (res) => {
                const data = await res.json().catch(() => ({}));
                if (!res.ok) fail(errorFromResponseBody(data, res.status) || 'Could not check this reply.');
                else if (current) setResult(data);
            })
            .catch((err) => fail(describeApiError(err, 'Could not check this reply.')));
        return () => { current = false; };
    }, [turnNo]);

    const clashes = result?.clashes || [];
    let summary = 'Checking this reply against what this chat remembers…';
    if (error) summary = error;
    else if (result && !result.checked) summary = 'This chat has no older memories to check this reply against yet.';
    else if (result && !clashes.length) {
        summary = `Nothing here goes against the ${result.checked} remembered facts I checked.`;
    } else if (result) {
        summary = 'These do not fit together. If the reply is wrong, edit or regenerate it. If the memory is wrong, correct it here.';
    }

    return (
        <section className="et-reply-check" aria-label="Memory check" aria-live="polite">
            <p className="et-reply-check__summary">{summary}</p>
            {clashes.map((clash) => (
                <div key={clash.note_id} className="et-reply-check__clash">
                    <p className="et-reply-check__said">This reply: “{clash.said}”</p>
                    <RememberedList facts={[clash]} />
                </div>
            ))}
        </section>
    );
}
