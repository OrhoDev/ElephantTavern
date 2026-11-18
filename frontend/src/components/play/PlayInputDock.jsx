import PlayInputZone from './PlayInputZone';
import { usePlayInput, usePlaySession } from '../../context/PlayProvider';
import { useSession } from '../../context/SessionProvider';

/**
 * Isolated composer so keystrokes do not re-render the turn list / App shell.
 */
export default function PlayInputDock({
    loading,
    generating,
    suggesting,
    playTurnProof,
    onSubmit,
    onStop,
    onSuggest,
    onStopSuggest,
    analystStrict,
    analystPending,
    onStateReverted = null,
    godPaused,
    backendReady,
    onNeedBackend,
    findOpen,
    findQuery,
    findCount,
    findIndex,
    onFindOpen,
    onFindQuery,
    onFindStep,
    onFindClose,
}) {
    const { input, slash } = usePlayInput();
    const {
        turns,
        refreshStoryChoices,
        chooseStoryChoice,
        choicesBusy,
    } = usePlaySession();
    const { sessionSystems } = useSession();
    let latestPlayTurn = null;
    for (let i = (turns || []).length - 1; i >= 0; i -= 1) {
        const row = turns[i];
        if (row?.diagnostics?.command_mode) continue;
        latestPlayTurn = row;
        break;
    }
    const storyChoicesEnabled = Boolean(sessionSystems?.story_choices);
    const latestReady = Boolean(
        latestPlayTurn
        && !latestPlayTurn._pending
        && !latestPlayTurn.isError
        && !String(latestPlayTurn.providerError || '').trim(),
    );
    const storyChoices = latestReady && Array.isArray(latestPlayTurn?.story_choices)
        ? latestPlayTurn.story_choices.filter(Boolean)
        : [];
    return (
        <>
            <div id="form_sheld" className="et-st-form-sheld">
                <div id="qr--bar" className="et-st-qr-bar" />
            </div>
            <PlayInputZone
                input={input}
                storyChoicesEnabled={storyChoicesEnabled && latestReady}
                storyChoices={storyChoices}
                choicesBusy={choicesBusy}
                onChooseStoryChoice={chooseStoryChoice}
                onRefreshStoryChoices={refreshStoryChoices}
            loading={loading}
            generating={generating}
            suggesting={suggesting}
            playTurnProof={playTurnProof}
            latestTurn={latestPlayTurn}
            slash={slash}
            onSubmit={onSubmit}
            onStop={onStop}
            onSuggest={onSuggest}
            onStopSuggest={onStopSuggest}
            analystStrict={analystStrict}
            analystPending={analystPending}
            onStateReverted={onStateReverted}
            godPaused={godPaused}
            backendReady={backendReady}
            onNeedBackend={onNeedBackend}
            findOpen={findOpen}
            findQuery={findQuery}
            findCount={findCount}
            findIndex={findIndex}
            onFindOpen={onFindOpen}
            onFindQuery={onFindQuery}
            onFindStep={onFindStep}
            onFindClose={onFindClose}
        />
        </>
    );
}
