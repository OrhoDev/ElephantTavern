import PlayInputZone from './PlayInputZone';
import { usePlayInput } from '../../context/PlayProvider';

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
    godPaused,
    backendReady,
    onNeedBackend,
}) {
    const { input, slash } = usePlayInput();
    return (
        <PlayInputZone
            input={input}
            loading={loading}
            generating={generating}
            suggesting={suggesting}
            playTurnProof={playTurnProof}
            slash={slash}
            onSubmit={onSubmit}
            onStop={onStop}
            onSuggest={onSuggest}
            onStopSuggest={onStopSuggest}
            analystStrict={analystStrict}
            analystPending={analystPending}
            godPaused={godPaused}
            backendReady={backendReady}
            onNeedBackend={onNeedBackend}
        />
    );
}
