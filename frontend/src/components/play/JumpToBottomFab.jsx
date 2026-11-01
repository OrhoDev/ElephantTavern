import { ArrowDown } from '@phosphor-icons/react';
import GhostButton from '../ui/GhostButton';
import { useNarrowLayout } from '../../hooks/useNarrowLayout';

export default function JumpToBottomFab({ visible, onClick }) {
    const narrow = useNarrowLayout();
    if (narrow || !visible) return null;
    return (
        <GhostButton
            type="button"
            className="play-jump-bottom-fab"
            onClick={onClick}
            title="Jump to latest message"
            aria-label="Jump to latest message"
        >
            <ArrowDown size={24} weight="bold" aria-hidden />
        </GhostButton>
    );
}
