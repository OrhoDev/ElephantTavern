import GhostButton from '../ui/GhostButton';
import { Icons } from '../ui/Icons';

/**
 * Icon-only rewind / branch controls (sits in the play message name row).
 */
export default function TurnTimelineActions({
    turnNo,
    disabled = false,
    onRewind,
    onBranch,
}) {
    const n = Number(turnNo);
    if (!Number.isFinite(n) || n < 1) return null;

    return (
        <div className="et-turn-timeline-actions" role="group" aria-label={`Timeline actions for turn ${n}`}>
            <GhostButton
                type="button"
                className="et-draft-btn et-draft-btn--icon et-turn-timeline-actions__btn"
                disabled={disabled}
                title={`Rewind to turn ${n} (later turns are deleted)`}
                aria-label={`Rewind to turn ${n}`}
                onClick={() => onRewind?.(n)}
            >
                <Icons.Rewind className="et-draft-icon" aria-hidden />
            </GhostButton>
            <GhostButton
                type="button"
                className="et-draft-btn et-draft-btn--icon et-turn-timeline-actions__btn"
                disabled={disabled}
                title={`Branch from turn ${n} (new session)`}
                aria-label={`Branch from turn ${n}`}
                onClick={() => onBranch?.(n)}
            >
                <Icons.Branch className="et-draft-icon" aria-hidden />
            </GhostButton>
        </div>
    );
}
