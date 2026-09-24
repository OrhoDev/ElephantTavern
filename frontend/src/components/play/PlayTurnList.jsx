import MangaPage from '../MangaPage';
import RegularTurn from '../RegularTurn';
import { aiBlocksFromTurn } from '../../utils/turnEditing.js';
import { readActiveDraft } from '../../utils/turnDrafts';

export default function PlayTurnList({
    turns,
    viewMode,
    loading,
    draftBusyTurnIdx,
    flashTurnIdx,
    scene,
    sessionPrefs,
    startChapter,
    characters,
    userChar,
    userCharLabel,
    portraitMap,
    portraitUrlForSpeaker,
    worldPortraitUrl,
    worldName,
    chatMode,
    sessionId,
    portraitScope,
    targetCharacterId,
    personaId,
    latestUserPromptOverrideRef,
    regenerateLatestTurn,
    selectDraftAtTurn,
    continueScene,
    canContinueScene,
    patchLatestTurn,
    patchTurnAt,
    onRewindTurn,
    onBranchTurn,
    onCopyMessage,
    onDeleteTurn,
}) {
    return turns.map((t, i) => {
        const activeDraft = readActiveDraft(t);
        const draftCount = Array.isArray(t?.drafts) ? t.drafts.length : 0;
        const activeIdx = activeDraft?.idx ?? 0;
        const isLatestTurn = i === turns.length - 1;
        const isTurnError = Boolean(t?.isError);
        const hasProviderError = Boolean(String(t?.providerError || '').trim());
        const displayAsError = isTurnError || hasProviderError;
        const hasDraftUi = !isTurnError && draftCount > 0 && (isLatestTurn || t?.bootstrap);
        const showMessageEdit =
            (hasDraftUi || (displayAsError && isLatestTurn))
            && !t?.diagnostics?.command_mode;
        const isDraftBusy = draftBusyTurnIdx === i;
        const messageEdit = showMessageEdit
            ? {
                canEditUser: !!String(t?.user_input || '').trim() && !displayAsError,
                canEditAi:
                    !displayAsError && !loading && aiBlocksFromTurn(t).length > 0,
                busy: loading || isDraftBusy,
                userOverrideRef: latestUserPromptOverrideRef,
                onRegenerateUser: regenerateLatestTurn,
                draftControls: isLatestTurn ? {
                    current: activeIdx,
                    total: Math.max(1, draftCount),
                    onPrev: hasDraftUi ? () => selectDraftAtTurn(i, activeIdx - 1) : null,
                    onNext: hasDraftUi ? () => selectDraftAtTurn(i, activeIdx + 1) : null,
                    onRegen: regenerateLatestTurn,
                    onContinue: (!displayAsError && canContinueScene) ? continueScene : null,
                } : null,
                onPatchAiPanels: (body) =>
                    isLatestTurn
                        ? patchLatestTurn(body)
                        : patchTurnAt(i, body),
            }
            : null;

        const sharedProps = {
            turn: t,
            idx: i,
            userChar,
            userCharLabel,
            portraitMap,
            portraitUrlForSpeaker,
            characters,
            messageEdit,
            onRewindTurn,
            onBranchTurn,
            onCopyMessage,
            onDeleteTurn,
            personaId,
            timelineDisabled: loading,
        };

        return (
            <div
                key={i}
                id={`et-turn-${i}`}
                className={`et-turn-wrap ${flashTurnIdx === i ? 'et-turn-wrap--flash' : ''} ${isDraftBusy ? 'et-turn-wrap--draft-loading' : ''}`}
            >
                {viewMode === 'panels' ? (
                    <MangaPage
                        {...sharedProps}
                        chapterTurns={Math.max(1, Number(sessionPrefs?.chapter_turns) || 20)}
                        chaptersEnabled={sessionPrefs?.chapters_enabled === true}
                        scene={scene}
                        chapterNames={sessionPrefs?.chapter_names}
                        startChapter={startChapter}
                        isLatestTurn={isLatestTurn}
                    />
                ) : (
                    <RegularTurn
                        {...sharedProps}
                        loading={loading}
                        inPlay
                        worldPortraitUrl={worldPortraitUrl}
                        worldName={worldName}
                        chatMode={chatMode}
                        sessionId={sessionId}
                        portraitScope={portraitScope}
                        targetCharacterId={targetCharacterId}
                        sessionPrefs={sessionPrefs}
                    />
                )}
            </div>
        );
    });
}
