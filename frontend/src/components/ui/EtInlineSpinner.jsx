/** Small inline spinner for buttons and compact loading states. */
export default function EtInlineSpinner({ className = '' }) {
    return (
        <span
            className={`et-inline-spinner ${className}`.trim()}
            role="status"
            aria-hidden
        />
    );
}
