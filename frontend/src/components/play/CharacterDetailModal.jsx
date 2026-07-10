import { useEffect } from 'react';
import GhostButton from '../ui/GhostButton';
import { Icons } from '../ui/Icons';
import CharacterDetailContent from './CharacterDetailContent';

export default function CharacterDetailModal({
    open,
    onClose,
    character,
    isPlayer = false,
    worldName = '',
    resourceConfig = [],
    showCooldowns = true,
    showStatusEffects = true,
    patchCharacter,
    directStatEdit,
    systemMath = null,
    refreshKey = 0,
}) {
    useEffect(() => {
        if (!open) return undefined;
        const onKey = (e) => {
            if (e.key === 'Escape') onClose?.();
        };
        window.addEventListener('keydown', onKey);
        return () => window.removeEventListener('keydown', onKey);
    }, [open, onClose]);

    if (!open || !character) return null;

    return (
        <div
            className="et-modal-overlay wing-char-modal-overlay"
            role="dialog"
            aria-modal="true"
            aria-labelledby="wing-char-modal-title"
            onClick={(e) => {
                if (e.target === e.currentTarget) onClose?.();
            }}
        >
            <div className="et-modal et-modal--wide wing-char-modal">
                <header className="et-modal__header wing-char-modal__header">
                    <h2 id="wing-char-modal-title" className="et-modal__title">
                        {character.name}
                    </h2>
                    <GhostButton
                        type="button"
                        className="et-draft-btn et-draft-btn--icon wing-char-modal__close"
                        onClick={onClose}
                        title="Close"
                        aria-label="Close character details"
                    >
                        <Icons.X className="et-draft-icon" aria-hidden />
                    </GhostButton>
                </header>
                <div className="et-modal__body wing-char-modal__body">
                    <CharacterDetailContent
                        character={character}
                        isPlayer={isPlayer}
                        worldName={worldName}
                        resourceConfig={resourceConfig}
                        showCooldowns={showCooldowns}
                        showStatusEffects={showStatusEffects}
                        patchCharacter={patchCharacter}
                        directStatEdit={directStatEdit}
                        systemMath={systemMath}
                        refreshKey={refreshKey}
                        variant="modal"
                    />
                </div>
            </div>
        </div>
    );
}
