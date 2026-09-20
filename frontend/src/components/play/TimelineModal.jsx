import { useEffect } from 'react';
import ModalCloseButton from '../ui/ModalCloseButton';
import TimelineTree from './TimelineTree';

export default function TimelineModal({
    open,
    onClose,
    sessionId,
    loadSession,
    onRewindTurn,
    onBranchTurn,
    refreshKey = 0,
    characters = [],
    userChar = '',
    userCharLabel = '',
    worldName = '',
    chatMode = '',
    personaId = '',
    targetCharacterId = '',
}) {
    useEffect(() => {
        if (!open) return undefined;
        const onKey = (e) => {
            if (e.key === 'Escape') onClose?.();
        };
        window.addEventListener('keydown', onKey);
        return () => window.removeEventListener('keydown', onKey);
    }, [open, onClose]);

    if (!open) return null;

    return (
        <div
            className="et-modal-overlay wing-char-modal-overlay"
            role="dialog"
            aria-modal="true"
            aria-labelledby="et-timeline-modal-title"
            onClick={(e) => {
                if (e.target === e.currentTarget) onClose?.();
            }}
        >
            <div className="et-modal et-modal--wide et-timeline-modal">
                <header className="et-modal__header wing-char-modal__header">
                    <h2 id="et-timeline-modal-title" className="et-modal__title">
                        Timeline
                    </h2>
                    <ModalCloseButton
                        onClick={onClose}
                        className="wing-char-modal__close"
                        label="Close timeline"
                    />
                </header>
                <div className="et-modal__body et-timeline-modal__body">
                    <TimelineTree
                        className="et-timeline-tree--modal"
                        sessionId={sessionId}
                        loadSession={loadSession}
                        onRewindTurn={onRewindTurn}
                        onBranchTurn={onBranchTurn}
                        refreshKey={refreshKey}
                        characters={characters}
                        userChar={userChar}
                        userCharLabel={userCharLabel}
                        worldName={worldName}
                        chatMode={chatMode}
                        personaId={personaId}
                        targetCharacterId={targetCharacterId}
                    />
                </div>
            </div>
        </div>
    );
}
