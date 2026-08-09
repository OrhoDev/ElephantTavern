import GhostButton from '../ui/GhostButton';

export default function JumpToBottomFab({ visible, onClick }) {
    if (!visible) return null;
    return (
        <GhostButton
            type="button"
            className="play-jump-bottom-fab"
            onClick={onClick}
            title="Jump to latest message"
            aria-label="Jump to latest message"
        >
            <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden>
                <path d="M12 5v14M6 13l6 6 6-6" strokeLinecap="round" strokeLinejoin="round" />
            </svg>
        </GhostButton>
    );
}
