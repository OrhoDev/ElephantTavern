import { forwardRef, useCallback, useEffect, useImperativeHandle, useLayoutEffect, useMemo, useRef, useState } from 'react';
import { Virtuoso } from 'react-virtuoso';
import PlayTurnRow from './PlayTurnRow';
import PlayChatSpinner from './PlayChatSpinner';
import {
    isScrollNearBottom,
    maxScrollTop,
    observePlayScrollStick,
    PLAY_SCROLL_NEAR_BOTTOM_PX,
    stickScrollToBottom,
} from '../../utils/scrollAnchor';

const PlayTurnList = forwardRef(function PlayTurnList(
    {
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
        scrollParentRef,
        scrollHostEpoch,
        turnPagination,
        loadingOlderTurns,
        fetchOlderTurns,
        onAtBottomChange,
    },
    ref,
) {
    const virtuosoRef = useRef(null);
    const atBottomRef = useRef(true);
    const holdScrollRef = useRef(false);
    const [firstItemIndex, setFirstItemIndex] = useState(0);
    const [scrollParent, setScrollParent] = useState(null);
    const prevLenRef = useRef(turns.length);
    const prevFirstTurnRef = useRef(null);

    useLayoutEffect(() => {
        setScrollParent(scrollParentRef?.current || null);
    }, [scrollParentRef, scrollHostEpoch, sessionId]);

    useImperativeHandle(ref, () => ({
        scrollToBottom: (behavior = 'auto') => {
            const el = scrollParentRef?.current;
            if (!el) return;
            const top = maxScrollTop(el);
            if (behavior === 'smooth') {
                el.scrollTo({ top, behavior: 'smooth' });
            } else {
                el.scrollTop = top;
            }
        },
        scrollToTurnIndex: (idx, behavior = 'smooth') => {
            if (idx < 0 || idx >= turns.length) return;
            document.getElementById(`et-turn-${idx}`)?.scrollIntoView({
                behavior,
                block: 'nearest',
            });
        },
    }), [scrollParentRef, turns.length]);

    useEffect(() => {
        const prevLen = prevLenRef.current;
        const nextLen = turns.length;
        const firstNo = Number(turns[0]?.turn ?? turns[0]?.turn_count ?? 0);
        if (nextLen > prevLen && prevFirstTurnRef.current != null && firstNo < prevFirstTurnRef.current) {
            setFirstItemIndex((prev) => prev - (nextLen - prevLen));
        }
        prevLenRef.current = nextLen;
        if (turns.length) prevFirstTurnRef.current = firstNo;
    }, [turns]);

    useEffect(() => {
        setFirstItemIndex(0);
        prevLenRef.current = turns.length;
        prevFirstTurnRef.current = turns.length
            ? Number(turns[0]?.turn ?? turns[0]?.turn_count ?? 0)
            : null;
    }, [sessionId]);

    const handleStartReached = useCallback(() => {
        if (!turnPagination?.hasOlder || loadingOlderTurns) return;
        fetchOlderTurns?.();
    }, [turnPagination?.hasOlder, loadingOlderTurns, fetchOlderTurns]);

    const handleAtBottom = useCallback((atBottom) => {
        atBottomRef.current = atBottom;
        onAtBottomChange?.(atBottom);
    }, [onAtBottomChange]);

    const latestStoryTurnIdx = useMemo(() => {
        for (let i = turns.length - 1; i >= 0; i -= 1) {
            if (!turns[i]?.diagnostics?.command_mode) return i;
        }
        return Math.max(0, turns.length - 1);
    }, [turns]);

    const latest = turns[turns.length - 1];
    const latestHasBody = Boolean(
        String(latest?.narration_text || '').trim()
        || (Array.isArray(latest?.panels) && latest.panels.length > 0),
    );
    const holdScrollOnRegen = Boolean(
        latest?._pending
        && !latestHasBody
        && !String(latest?.user_input || '').trim(),
    );
    holdScrollRef.current = holdScrollOnRegen;

    const latestStreamKey = latest
        ? `${latest._pending ? 1 : 0}:${latest._isStreaming ? 1 : 0}:${(latest.panels?.length ?? 0)}:${String(latest.narration_text || '').length}`
        : '';

    useEffect(() => {
        const el = scrollParentRef?.current;
        if (!el) return undefined;
        return observePlayScrollStick(el, () => {
            if (holdScrollRef.current) return false;
            return atBottomRef.current || isScrollNearBottom(el, PLAY_SCROLL_NEAR_BOTTOM_PX);
        });
    }, [scrollParent, scrollParentRef]);

    useLayoutEffect(() => {
        const el = scrollParentRef?.current;
        if (!el || holdScrollOnRegen) return;
        if (!atBottomRef.current && !isScrollNearBottom(el, PLAY_SCROLL_NEAR_BOTTOM_PX)) return;
        stickScrollToBottom(el);
    }, [latestStreamKey, holdScrollOnRegen, scrollParentRef]);

    if (!turns.length || !scrollParent) {
        return null;
    }

    return (
        <Virtuoso
            key={`${sessionId || 'play'}-${scrollHostEpoch}`}
            ref={virtuosoRef}
            customScrollParent={scrollParent}
            firstItemIndex={firstItemIndex}
            totalCount={turns.length}
            initialTopMostItemIndex={Math.max(0, turns.length - 1)}
            followOutput={false}
            atBottomThreshold={PLAY_SCROLL_NEAR_BOTTOM_PX}
            atBottomStateChange={handleAtBottom}
            startReached={handleStartReached}
            components={{
                Header: () => (
                    loadingOlderTurns ? (
                        <div className="play-turn-list__older-loading" role="status">
                            <PlayChatSpinner />
                        </div>
                    ) : turnPagination?.hasOlder ? (
                        <div className="play-turn-list__older-hint">Scroll up for earlier turns</div>
                    ) : null
                ),
                Footer: () => <div className="play-scroll-anchor" aria-hidden />,
            }}
            itemContent={(index) => {
                const idx = index - firstItemIndex;
                const t = turns[idx];
                if (!t) return null;
                return (
                    <PlayTurnRow
                        turn={t}
                        idx={idx}
                        viewMode={viewMode}
                        loading={loading}
                        draftBusyTurnIdx={draftBusyTurnIdx}
                        flashTurnIdx={flashTurnIdx}
                        scene={scene}
                        sessionPrefs={sessionPrefs}
                        startChapter={startChapter}
                        characters={characters}
                        userChar={userChar}
                        userCharLabel={userCharLabel}
                        portraitMap={portraitMap}
                        portraitUrlForSpeaker={portraitUrlForSpeaker}
                        worldPortraitUrl={worldPortraitUrl}
                        worldName={worldName}
                        chatMode={chatMode}
                        sessionId={sessionId}
                        portraitScope={portraitScope}
                        targetCharacterId={targetCharacterId}
                        personaId={personaId}
                        isLatestTurn={idx === latestStoryTurnIdx}
                        latestUserPromptOverrideRef={latestUserPromptOverrideRef}
                        regenerateLatestTurn={regenerateLatestTurn}
                        selectDraftAtTurn={selectDraftAtTurn}
                        continueScene={continueScene}
                        canContinueScene={canContinueScene}
                        patchLatestTurn={patchLatestTurn}
                        patchTurnAt={patchTurnAt}
                        onRewindTurn={onRewindTurn}
                        onBranchTurn={onBranchTurn}
                        onCopyMessage={onCopyMessage}
                        onDeleteTurn={onDeleteTurn}
                    />
                );
            }}
        />
    );
});

export default PlayTurnList;
