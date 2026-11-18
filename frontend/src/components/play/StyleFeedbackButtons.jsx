import { ThumbsDown, ThumbsUp } from '@phosphor-icons/react';
import GhostButton from '../ui/GhostButton';
import { pinTurnNumber } from './PinMessageButton';

/**
 * Thumbs for /good|/bad on a narrated turn. Calls onRate({ sentiment, turn }).
 */
export default function StyleFeedbackButtons({
    turn,
    hasNarration = false,
    busy = false,
    sentiment = null,
    onRate = null,
}) {
    const turnNo = pinTurnNumber(turn);
    if (turnNo == null || !hasNarration || typeof onRate !== 'function') return null;
    const rating = sentiment === 'good' || sentiment === 'bad' ? sentiment : null;
    const disabled = !!busy;

    const rate = (next) => {
        if (disabled) return;
        onRate({ sentiment: next, turn: turnNo });
    };

    return (
        <>
            <GhostButton
                type="button"
                className={`et-msg-pencil__btn et-draft-btn et-draft-btn--icon${rating === 'good' ? ' et-msg-feedback--good' : ''}`}
                disabled={disabled}
                onMouseDown={(e) => e.preventDefault()}
                onClick={() => rate('good')}
                title={rating === 'good' ? 'Remove like' : 'Like this narration'}
                aria-label={rating === 'good' ? 'Remove like' : 'Like narration'}
                aria-pressed={rating === 'good'}
            >
                <ThumbsUp
                    size={16}
                    weight={rating === 'good' ? 'fill' : 'bold'}
                    className="et-draft-icon"
                    aria-hidden
                />
            </GhostButton>
            <GhostButton
                type="button"
                className={`et-msg-pencil__btn et-draft-btn et-draft-btn--icon${rating === 'bad' ? ' et-msg-feedback--bad' : ''}`}
                disabled={disabled}
                onMouseDown={(e) => e.preventDefault()}
                onClick={() => rate('bad')}
                title={rating === 'bad' ? 'Remove dislike' : 'Dislike this narration'}
                aria-label={rating === 'bad' ? 'Remove dislike' : 'Dislike narration'}
                aria-pressed={rating === 'bad'}
            >
                <ThumbsDown
                    size={16}
                    weight={rating === 'bad' ? 'fill' : 'bold'}
                    className="et-draft-icon"
                    aria-hidden
                />
            </GhostButton>
        </>
    );
}
