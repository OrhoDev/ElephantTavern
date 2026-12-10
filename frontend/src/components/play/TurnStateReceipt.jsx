import { useCallback, useEffect, useMemo, useState } from 'react';
import GhostButton from '../ui/GhostButton';
import { useNotifications } from '../../context/NotificationContext';
import { describeApiError, errorFromResponseBody } from '../../utils/apiError';
import { API_BASE } from '../../utils/apiBase';
import {
    buildTurnStateReceipt,
    resolveTurnStateProof,
} from './turnProofCopy';

/**
 * Sheet updates under the narration. Undo only on the latest turn for facts
 * POST /api/memory/analyst/revert can clear.
 */
export default function TurnStateReceipt({
    turn,
    isLatestTurn = false,
    busy = false,
    analystPending = false,
    onStateReverted = null,
    /** Composer strip above the input — no section chrome. */
    compact = false,
}) {
    const { notify } = useNotifications();
    const [undoneKeys, setUndoneKeys] = useState(() => new Set());
    const [rowBusy, setRowBusy] = useState({});

    const source = useMemo(() => resolveTurnStateProof(turn), [turn]);
    const canOfferUndo = Boolean(isLatestTurn && !busy && !analystPending);
    const rows = useMemo(
        () => buildTurnStateReceipt(source, {
            canUndo: canOfferUndo,
            scene: turn?.scene || '',
        }),
        [source, canOfferUndo, turn?.scene],
    );

    useEffect(() => {
        setUndoneKeys(new Set());
        setRowBusy({});
    }, [turn?.turn, turn?.active_draft_index, source]);

    const onUndo = useCallback(async (row) => {
        if (!row?.revertBody || !row.canUndo || undoneKeys.has(row.key)) return;
        setRowBusy((prev) => ({ ...prev, [row.key]: true }));
        try {
            const res = await fetch(`${API_BASE}/api/memory/analyst/revert`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify(row.revertBody),
            });
            const data = await res.json().catch(() => ({}));
            if (res.ok && data.status === 'reverted') {
                setUndoneKeys((prev) => new Set(prev).add(row.key));
                if (typeof onStateReverted === 'function') {
                    await onStateReverted();
                }
            } else {
                notify(errorFromResponseBody(data, res.status) || data.error || 'Could not undo that change.', 'error');
            }
        } catch (err) {
            notify(describeApiError(err, 'Could not undo that change.'), 'error');
        }
        setRowBusy((prev) => ({ ...prev, [row.key]: false }));
    }, [undoneKeys, onStateReverted, notify]);

    if (!rows.length) return null;

    return (
        <div
            className={`et-state-receipt${compact ? ' et-state-receipt--composer' : ''}`}
            aria-label="Sheet updates"
        >
            <ul className="et-state-receipt__list">
                {rows.map((row) => {
                    const undone = undoneKeys.has(row.key);
                    return (
                        <li
                            key={row.key}
                            className={`et-state-receipt__row${undone ? ' et-state-receipt__row--undone' : ''}`}
                        >
                            <span className="et-state-receipt__text">{row.text}</span>
                            {undone ? (
                                <span className="et-state-receipt__badge">Undone</span>
                            ) : row.canUndo ? (
                                <GhostButton
                                    type="button"
                                    className="et-state-receipt__undo"
                                    disabled={!!rowBusy[row.key] || busy || analystPending}
                                    onClick={() => onUndo(row)}
                                >
                                    {rowBusy[row.key] ? '…' : 'Undo'}
                                </GhostButton>
                            ) : null}
                        </li>
                    );
                })}
            </ul>
        </div>
    );
}
