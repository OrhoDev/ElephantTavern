import { PushPin } from '@phosphor-icons/react';
import GhostButton from '../ui/GhostButton';

export function pinTurnNumber(turnNo) {
    const n = Number(turnNo);
    return Number.isFinite(n) && n >= 0 ? n : null;
}

export function isMessagePinned(pins, turn, role) {
    const n = pinTurnNumber(turn);
    if (n == null) return false;
    return (Array.isArray(pins) ? pins : []).some(
        (row) => Number(row?.turn) === n && String(row?.role || '') === role,
    );
}

export default function PinMessageButton({
    turn,
    role,
    text,
    pins = [],
    busy = false,
    onToggle,
}) {
    const turnNo = pinTurnNumber(turn);
    const snapshot = String(text ?? '').trim();
    if (turnNo == null || !snapshot || typeof onToggle !== 'function') return null;
    const pinned = isMessagePinned(pins, turnNo, role);
    return (
        <GhostButton
            type="button"
            className={`et-msg-pencil__btn et-draft-btn et-draft-btn--icon${pinned ? ' et-msg-pin--on' : ''}`}
            disabled={busy}
            onMouseDown={(e) => e.preventDefault()}
            onClick={() => onToggle({ turn: turnNo, role, text: snapshot, pinned: !pinned })}
            title={pinned ? 'Unpin' : 'Pin'}
            aria-label={pinned ? 'Unpin' : 'Pin'}
            aria-pressed={pinned}
        >
            <PushPin
                size={16}
                weight={pinned ? 'fill' : 'bold'}
                className="et-draft-icon"
                aria-hidden
            />
        </GhostButton>
    );
}
