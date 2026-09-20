import EtInlineSpinner from '../ui/EtInlineSpinner';

/** Spinner for HUD fields that wait on the turn or deferred analyst. */
export default function AnalystPendingMark({
    pending = false,
    hideValueWhenPending = false,
    label = 'Updating world state',
    children,
    className = '',
}) {
    const text = children == null ? null : children;
    const hideValue = pending && hideValueWhenPending;
    return (
        <span
            className={`et-analyst-pending ${pending ? 'is-pending' : ''} ${hideValue ? 'hides-value' : ''} ${className}`.trim()}
            aria-busy={pending || undefined}
        >
            {hideValue ? null : (
                <span className="et-analyst-pending__value">{text}</span>
            )}
            {pending ? (
                <EtInlineSpinner className="et-analyst-pending__spin" />
            ) : null}
            {pending ? <span className="et-sr-only">{label}</span> : null}
        </span>
    );
}

export function analystPendingSurfaceClass(pending, extra = '') {
    return `et-analyst-pending-surface${pending ? ' is-pending' : ''}${extra ? ` ${extra}` : ''}`;
}
