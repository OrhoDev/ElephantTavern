import { useLayoutEffect, useRef } from 'react';
import RegularTurn from '../RegularTurn';
import { aiBlocksFromTurn } from '../../utils/turnEditing.js';
import { nextDraftAction, readActiveDraft } from '../../utils/turnDrafts';

export default function PlayTurnRow({
    turn,
    idx,
    loading,
    draftBusyTurnIdx,
    flashTurnIdx,
    sessionPrefs,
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
    isLatestTurn,
    latestUserPromptOverrideRef,
    regenerateLatestTurn,
    selectDraftAtTurn,
    continueScene,
    canContinueScene,
    backendReady = true,
    patchLatestTurn,
    patchTurnAt,
    onRewindTurn,
    onBranchTurn,
    onCopyMessage,
    onDeleteTurn,
    pinnedMessages = [],
    onTogglePin = null,
    styleFeedbackByTurn = {},
    onRateNarration = null,
    findQuery = '',
    findActive = null,
}) {
    const activeDraft = readActiveDraft(turn);
    const draftCount = Array.isArray(turn?.drafts) ? turn.drafts.length : 0;
    const activeIdx = activeDraft?.idx ?? 0;
    const isTurnError = Boolean(turn?.isError);
    const hasProviderError = Boolean(String(turn?.providerError || '').trim());
    const displayAsError = isTurnError || hasProviderError;
    const hasDraftUi = !isTurnError && draftCount > 0 && (isLatestTurn || turn?.bootstrap);
    const nextAction = hasDraftUi ? nextDraftAction(activeIdx, draftCount) : 'none';
    const showMessageEdit =
        (hasDraftUi || (displayAsError && isLatestTurn))
        && !turn?.diagnostics?.command_mode;
    const isDraftBusy = draftBusyTurnIdx === idx;
    const messageEdit = showMessageEdit
        ? {
            // A failed regenerate still has its saved turn, so its message stays editable.
            canEditUser: !!String(turn?.user_input || '').trim() && !isTurnError,
            canEditAi:
                !displayAsError && !loading && aiBlocksFromTurn(turn).length > 0,
            busy: loading || isDraftBusy,
            userOverrideRef: latestUserPromptOverrideRef,
            onRegenerateUser: backendReady ? regenerateLatestTurn : null,
            draftControls: isLatestTurn ? {
                current: activeIdx,
                total: Math.max(1, draftCount),
                onFirst: hasDraftUi ? () => selectDraftAtTurn(idx, 0) : null,
                onPrev: hasDraftUi ? () => selectDraftAtTurn(idx, activeIdx - 1) : null,
                onNext: nextAction === 'select'
                    ? () => selectDraftAtTurn(idx, activeIdx + 1)
                    : nextAction === 'generate' && backendReady
                        ? () => regenerateLatestTurn()
                        : null,
                onLast: hasDraftUi ? () => selectDraftAtTurn(idx, Math.max(0, draftCount - 1)) : null,
                nextGenerates: nextAction === 'generate' && backendReady,
                onRegen: backendReady ? regenerateLatestTurn : null,
                onRegenWithNote: backendReady && !displayAsError ? (note) => regenerateLatestTurn({ note }) : null,
                onContinue: (!displayAsError && canContinueScene && backendReady) ? continueScene : null,
            } : null,
            onPatchAiPanels: (body) =>
                (isLatestTurn ? patchLatestTurn(body) : patchTurnAt(idx, body)),
        }
        : null;

    const wrapRef = useRef(null);
    const bodyHeightRef = useRef(0);
    const hasNarrationBody = Boolean(
        String(turn?.narration_text || '').trim()
        || (Array.isArray(turn?.panels) && turn.panels.length > 0),
    );
    const regenClearsBody = Boolean(
        isLatestTurn
        && turn?._pending
        && !hasNarrationBody
        && !String(turn?.user_input || '').trim(),
    );

    useLayoutEffect(() => {
        if (!isLatestTurn) return;
        if (turn?._pending && String(turn?.user_input || '').trim()) {
            bodyHeightRef.current = 0;
        }
    }, [isLatestTurn, turn?._pending, turn?.user_input]);

    useLayoutEffect(() => {
        if (!isLatestTurn || !wrapRef.current) return;
        if (hasNarrationBody && !turn?._pending) {
            const h = wrapRef.current.offsetHeight;
            if (h > 0) bodyHeightRef.current = h;
        }
    }, [isLatestTurn, hasNarrationBody, turn?._pending, turn?.panels, turn?.narration_text]);

    const savedBodyMin = bodyHeightRef.current;
    const liveBodyHeight = wrapRef.current?.offsetHeight ?? 0;
    const holdRegenHeight =
        isLatestTurn
        && savedBodyMin > 0
        && (
            regenClearsBody
            || (turn?._pending && liveBodyHeight > 0 && liveBodyHeight < savedBodyMin - 4)
        )
            ? { minHeight: `${savedBodyMin}px` }
            : undefined;

    const sharedProps = {
        turn,
        idx,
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
        pinnedMessages,
        onTogglePin,
        styleFeedbackByTurn,
        onRateNarration,
        personaId,
        timelineDisabled: loading,
    };

    return (
        <div
            ref={wrapRef}
            id={`et-turn-${idx}`}
            className={`et-turn-wrap ${flashTurnIdx === idx ? 'et-turn-wrap--flash' : ''} ${isDraftBusy ? 'et-turn-wrap--draft-loading' : ''}${regenClearsBody ? ' et-turn-wrap--regen-hold' : ''}`}
            style={holdRegenHeight}
        >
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
                findQuery={findQuery}
                findActive={findActive}
                isLatestTurn={isLatestTurn}
            />
        </div>
    );
}
