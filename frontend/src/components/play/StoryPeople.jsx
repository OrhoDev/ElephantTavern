import { useEffect, useState } from 'react';
import { useNotifications } from '../../context/NotificationContext';
import { describeApiError, errorFromResponseBody } from '../../utils/apiError';
import { API_BASE } from '../../utils/apiBase';
import WingSection from './WingSection';

const label = (key) => key.replace(/_/g, ' ');

/**
 * People the story made up. Each can be given a full character card, which lets the
 * narrator bring them into this chat's scenes. `refreshKey` changes after every reply.
 */
export default function StoryPeople({ refreshKey }) {
    const { notify } = useNotifications();
    const [people, setPeople] = useState([]);
    const [busyId, setBusyId] = useState(null);
    const [changes, setChanges] = useState(0);

    useEffect(() => {
        let current = true;
        fetch(`${API_BASE}/api/session/people`)
            .then((res) => (res.ok ? res.json() : null))
            .then((data) => { if (current) setPeople(data?.people || []); }, () => {});
        return () => { current = false; };
    }, [refreshKey, changes]);

    const send = async (person, what) => {
        setBusyId(person.id);
        try {
            const res = await fetch(`${API_BASE}/api/session/people/${person.id}/${what}`, { method: 'POST' });
            const data = await res.json().catch(() => ({}));
            if (!res.ok) notify(errorFromResponseBody(data, res.status) || 'Could not change that person.', 'error');
            else if (what === 'keep') notify(`${data.name} has a character card now. You can edit it in Studio.`, 'success');
            setChanges((n) => n + 1);
        } catch (err) {
            notify(describeApiError(err, 'Could not change that person.'), 'error');
        }
        setBusyId(null);
    };

    if (!people.length) return null;
    return (
        <WingSection title={`Met in this story (${people.length})`}>
            {people.map((person) => (
                <div key={person.id} className="diag-snippet">
                    <div className="diag-snippet__head">
                        <strong className="diag-snippet__title">{person.name}</strong>
                        {person.character_id ? <span className="diag-snippet__meta">Has a character card</span> : null}
                    </div>
                    {Object.entries(person.facts).map(([key, value]) => (
                        <p key={key} className="diag-snippet__body">{label(key)}: {value}</p>
                    ))}
                    {person.character_id ? null : (
                        <div className="et-memory-actions">
                            <button
                                type="button"
                                className="diag-snippet__more"
                                disabled={busyId !== null}
                                onClick={() => send(person, 'keep')}
                            >
                                {busyId === person.id ? 'Working…' : 'Keep as a character'}
                            </button>
                            <button
                                type="button"
                                className="diag-snippet__more"
                                disabled={busyId !== null}
                                onClick={() => send(person, 'dismiss')}
                            >
                                Not a person
                            </button>
                        </div>
                    )}
                </div>
            ))}
        </WingSection>
    );
}
