import BackLink from '../ui/BackLink';
import GhostButton from '../ui/GhostButton';
import { Icons } from '../ui/Icons';
import CharacterDetailContent from './CharacterDetailContent';

export default function CharacterDetailPanel({
    character,
    isPlayer = false,
    onBack,
    onExpand,
    backLabel = 'Scene',
    worldName = '',
    resourceConfig = [],
    showCooldowns = true,
    showStatusEffects = true,
    patchCharacter,
    godEdit,
    directStatEdit,
    systemMath = null,
    refreshKey = 0,
    statePending = false,
    locationPending = false,
}) {
    if (!character) return null;

    return (
        <div className="wing-char-detail">
            <header className="wing-char-detail__head">
                <BackLink className="wing-char-detail__back" onClick={onBack}>
                    {backLabel}
                </BackLink>
                <div className="wing-char-detail__head-actions">
                    {onExpand ? (
                        <GhostButton
                            type="button"
                            className="et-draft-btn et-draft-btn--icon wing-char-detail__expand"
                            onClick={onExpand}
                            title="Open full character sheet"
                            aria-label="Open full character sheet"
                        >
                            <Icons.Expand className="et-draft-icon" aria-hidden />
                        </GhostButton>
                    ) : null}
                </div>
            </header>

            <CharacterDetailContent
                character={character}
                isPlayer={isPlayer}
                worldName={worldName}
                resourceConfig={resourceConfig}
                showCooldowns={showCooldowns}
                showStatusEffects={showStatusEffects}
                patchCharacter={patchCharacter}
                godEdit={godEdit}
                directStatEdit={directStatEdit}
                systemMath={systemMath}
                refreshKey={refreshKey}
                variant="panel"
                statePending={statePending}
                locationPending={locationPending}
            />
        </div>
    );
}
