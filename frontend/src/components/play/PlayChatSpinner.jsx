/** Minimal inline spinner for play chat loading (empty or in-thread). */
export default function PlayChatSpinner({ label = 'Thinking', showLabel = false }) {
    return (
        <div className="play-chat-spinner-wrap" role="status" aria-live="polite" aria-busy="true" aria-label={label}>
            <span className="play-chat-spinner" aria-hidden />
            {showLabel ? <span className="play-chat-spinner-label">{label}</span> : null}
        </div>
    );
}
