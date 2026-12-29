import { createContext, useContext, useMemo, useState } from 'react';
import { useChatState } from '../hooks/useChatState';
import { useSlashCommandInput } from '../hooks/useSlashCommandInput';
import { useSession } from './SessionProvider';

const PlaySessionContext = createContext(null);
const PlayInputContext = createContext(null);

/** Stable slash menu setters for turn submit (avoid tying App to composer re-renders). */
export const playSlashUiRef = { current: null };

function sessionDeps(chat) {
    return [
        chat.turns,
        chat.characters,
        chat.scene,
        chat.sceneDisplay,
        chat.loading,
        chat.generating,
        chat.suggesting,
        chat.analystPending,
        chat.turnCount,
        chat.worldState,
        chat.turnLog,
        chat.turnPagination,
        chat.loadingOlderTurns,
        chat.eventLog,
        chat.lastDiagnostics,
        chat.playTurnProof,
        chat.playRailHints,
        chat.chronoState,
        chat.sessionPrefs,
        chat.globalInventory,
        chat.sessionId,
        chat.chatMode,
        chat.targetCharacterId,
        chat.savedSessions,
        chat.sessionsLoaded,
        chat.draftBusyTurnIdx,
        chat.latestUserPromptOverrideRef,
        chat.setTurns,
        chat.setCharacters,
        chat.setScene,
        chat.setSceneDisplay,
        chat.setLoading,
        chat.setTurnCount,
        chat.setWorldState,
        chat.setTurnLog,
        chat.setEventLog,
        chat.setLastDiagnostics,
        chat.setChronoState,
        chat.setSessionPrefs,
        chat.setGlobalInventory,
        chat.setSessionId,
        chat.setChatMode,
        chat.setSavedSessions,
        chat.setSessionsLoaded,
        chat.submitTurn,
        chat.stopTurn,
        chat.suggestReply,
        chat.stopSuggest,
        chat.continueScene,
        chat.canContinueScene,
        chat.refreshStoryChoices,
        chat.chooseStoryChoice,
        chat.choicesBusy,
        chat.loadSession,
        chat.fetchOlderTurns,
        chat.performInit,
        chat.parkPlaySession,
        chat.newSimulation,
        chat.patchTurnByTurnNumber,
        chat.regenerateLatestTurn,
        chat.patchLatestTurn,
        chat.patchTurnAt,
        chat.selectDraftAtTurn,
        chat.patchCharacter,
        chat.godEdit,
        chat.refetchSessions,
        chat.fetchSessionsOnMount,
        chat.renameSession,
        chat.deleteSession,
        chat.exportSession,
        chat.importSession,
        chat.rewindToTurn,
        chat.deleteTurn,
        chat.pinnedMessages,
        chat.toggleMessagePin,
        chat.branchFromTurn,
        chat.normalizeTurn,
        chat.withActiveDraftApplied,
    ];
}

export function PlayProvider({ onNotify, roster = [], children }) {
    const [input, setInput] = useState('');
    const { worldConfig = {}, userChar = '', sessionSystems } = useSession();
    const chat = useChatState({
        onNotify,
        input,
        setInput,
        storyChoices: Boolean(sessionSystems?.story_choices),
    });
    const slash = useSlashCommandInput({
        input,
        setInput,
        roster,
        characters: chat.characters,
        globalInventory: chat.globalInventory,
        turns: chat.turnLog?.length ? chat.turnLog : chat.turns,
        worldConfig,
        userChar,
    });
    playSlashUiRef.current = slash;

    const sessionValue = useMemo(() => {
        const {
            input: _i,
            setInput: _s,
            ...session
        } = chat;
        return session;
        // sessionDeps lists every field on purpose: `chat` is a new object each render.
        // eslint-disable-next-line react-hooks/use-memo, react-hooks/exhaustive-deps
    }, sessionDeps(chat));

    const inputValue = useMemo(
        () => ({ input, setInput, slash }),
        [input, setInput, slash],
    );

    return (
        <PlaySessionContext.Provider value={sessionValue}>
            <PlayInputContext.Provider value={inputValue}>
                {children}
            </PlayInputContext.Provider>
        </PlaySessionContext.Provider>
    );
}

/** Play state that should not re-render on every composer keystroke. */
export function usePlaySession() {
    const ctx = useContext(PlaySessionContext);
    if (!ctx) {
        throw new Error('usePlaySession must be used within PlayProvider');
    }
    return ctx;
}

/** Composer text and slash menus — updates on each keystroke. */
export function usePlayInput() {
    const ctx = useContext(PlayInputContext);
    if (!ctx) {
        throw new Error('usePlayInput must be used within PlayProvider');
    }
    return ctx;
}

/** @deprecated Prefer usePlaySession + usePlayInput in hot paths. */
export function usePlay() {
    const session = usePlaySession();
    const inputCtx = usePlayInput();
    return useMemo(
        () => ({ ...session, ...inputCtx }),
        [session, inputCtx],
    );
}
