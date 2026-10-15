import { parseUserInputSegments, userBodyForPlay } from '../../utils/userInputSegments';
import { splitPlayerOoc } from '../../utils/ooc';

export {
    parseUserInputSegments,
    stripUserThoughtQuotes,
    stripUserActionQuotes,
    userBodyForPlay,
} from '../../utils/userInputSegments';

function MangaUserSegment({ seg, userName, init }) {
    if (seg.type === 'dialogue') {
        return (
            <div className="portrait-unit portrait-unit-left apo">
                <div className="portrait-bubble">
                    <span className="spk">{userName || 'You'}</span>
                    <p>{seg.text}</p>
                </div>
                <div className="portrait-head" style={{ background: '#222' }}>
                    <span className="portrait-init">{init}</span>
                </div>
            </div>
        );
    }
    if (seg.type === 'thought') {
        return (
            <div className="p-tho asl">
                <span className="tl">Your thought</span>
                <p>{seg.text}</p>
            </div>
        );
    }
    if (seg.type === 'prose_emphasis' || seg.type === 'action_emphasis') {
        return (
            <div className="p-imp ash">
                <div className="speedlines" />
                <span>{seg.text}</span>
            </div>
        );
    }
    if (seg.type === 'prose' || seg.type === 'action') {
        return (
            <div className="p-user-action asl">
                <span className="ua-label">Your action</span>
                <h2>{seg.text}</h2>
            </div>
        );
    }
    return (
        <div className="p-user-action asl">
            <span className="ua-label">Narration</span>
            <h2>{seg.text}</h2>
        </div>
    );
}

export default function UserAction({ text, userName, ooc }) {
    const split = splitPlayerOoc(text);
    const raw = userBodyForPlay(split.ic, userName);
    const segments = parseUserInputSegments(raw);
    const init = (userName || 'U').slice(0, 2).toUpperCase();
    const oocNote = String(ooc || split.ooc || '').trim();

    const body = (() => {
    if (segments.length > 1 || segments.some((s) => s.type !== 'narration')) {
        return (
            <div className="flow-clear" style={{ display: 'grid', gap: '0.45rem' }}>
                {segments.map((seg, idx) => (
                    <MangaUserSegment key={idx} seg={seg} userName={userName} init={init} />
                ))}
            </div>
        );
    }

    const only = segments[0];
    if (only?.type === 'dialogue') {
        return (
            <div className="flow-clear">
                <MangaUserSegment seg={only} userName={userName} init={init} />
            </div>
        );
    }

    if (only?.type === 'thought') {
        return (
            <div className="flow-clear">
                <div className="p-tho asl">
                    <span className="tl">Your thought</span>
                    <p>{only.text}</p>
                </div>
            </div>
        );
    }

    if (only?.type === 'prose_emphasis' || only?.type === 'action_emphasis') {
        return (
            <div className="flow-clear">
                <div className="p-imp ash">
                    <div className="speedlines" />
                    <span>{only.text}</span>
                </div>
            </div>
        );
    }

    if (only?.type === 'prose' || only?.type === 'action') {
        return (
            <div className="flow-clear">
                <div className="p-user-action asl">
                    <span className="ua-label">Your action</span>
                    <h2>{only.text}</h2>
                </div>
            </div>
        );
    }

    if (!raw && oocNote) {
        return (
            <div className="flow-clear">
                <div className="p-user-action asl">
                    <span className="ua-label">OOC only</span>
                    <h2>{oocNote}</h2>
                </div>
            </div>
        );
    }

    return (
        <div className="flow-clear">
            <div className="p-user-action asl">
                <span className="ua-label">Narration</span>
                <h2>{only?.text || raw}</h2>
            </div>
        </div>
    );
    })();

    return (
        <>
            {body}
            {oocNote && raw ? (
                <div className="rt-play-ooc" title="Out-of-character directive for this turn">
                    <span className="rt-play-ooc__label">OOC</span>
                    <span className="rt-play-ooc__text">{oocNote}</span>
                </div>
            ) : null}
        </>
    );
}
