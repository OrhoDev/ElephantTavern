import React from 'react';
import { getChapterName } from '../utils/chapterNames';
import Panel from './panels/Panel';
import PortraitUnit from './panels/PortraitUnit';
import UserAction from './panels/UserAction';
import PlayMessagePencil from './play/PlayMessagePencil';
import TurnTimelineActions from './play/TurnTimelineActions';
import MessageBubbleActions from './play/MessageBubbleActions';
import { aiBlocksFromTurn, blocksToEditablePlain } from '../utils/turnEditing';
import { narrationNeedsClientParse } from '../utils/narrationBlocks';
import { parseNarration } from '../utils/parser';
import { resolveUserDisplayName } from '../utils/userDisplayName';

export default function MangaPage({
    turn,
    idx,
    scene,
    portraitMap,
    portraitUrlForSpeaker,
    userChar,
    userCharLabel = '',
    startChapter,
    chapterNames = null,
    chapterTurns = 20,
    chaptersEnabled = false,
    characters = [],
    isLatestTurn = false,
    messageEdit = null,
    onRewindTurn,
    onBranchTurn,
    onCopyMessage,
    onDeleteTurn,
    timelineDisabled,
}) {
    const engineError = turn.isError
        ? String(turn.text || '').trim()
        : String(turn.providerError || '').trim();
    if (engineError) return (
        <div className="manga-page asl">
            <div className="p-imp ash flow-clear" role="alert">
                <div className="speedlines" />
                <span style={{ fontSize: '1.4rem', whiteSpace: 'pre-wrap' }}>{engineError}</span>
            </div>
        </div>
    );

    const span = Math.max(1, Number(chapterTurns) || 20);
    const chN = Math.floor(idx / span) + 1;
    const isChStart = chaptersEnabled && idx % span === 0;
    const currentChName = chaptersEnabled
        ? (getChapterName(chapterNames, chN)
            || ((chN === 1 && startChapter) ? String(startChapter).trim() : ''))
        : '';

    let userActionText = turn.user_input || '';
    let rawPanels = [];

    if (turn.panels && turn.panels.length > 0) {
        turn.panels.forEach(p => {
            if (p.type === 'user_action') { userActionText = userActionText || p.text; }
            else if (p.type === 'narration') {
                if (narrationNeedsClientParse(p.text)) {
                    rawPanels.push(...parseNarration(p.text, { characters }));
                } else {
                    rawPanels.push({ type: 'explanation', text: String(p.text || '').trim() });
                }
            }
            else if (p.type === 'dialogue') rawPanels.push({ type: 'dialogue', speaker: p.speaker, text: p.text, shout: p.text?.endsWith('!') });
            else if (p.type === 'thought') rawPanels.push({ type: 'thought', speaker: p.speaker, text: p.text });
            else if (p.type === 'impact') {
                const cleanText = p.text.replace(/[*💥]/gu, '').trim();
                if (cleanText.includes(' 0 ')) { /* suppress */ }
                else {
                    const wordCount = cleanText.split(/\s+/).length;
                    const hasDigit = /\d/.test(cleanText);
                    if (wordCount <= 4 && !hasDigit) rawPanels.push({ type: 'impact', text: cleanText });
                    else rawPanels.push({ type: 'exclamation', text: cleanText });
                }
            }
            else if (p.type === 'system') rawPanels.push({ type: 'sys_event', text: p.text.replace('⚙️', '').trim() });
        });
    } else {
        const fallback = turn.narration || turn.text || '';
        if (narrationNeedsClientParse(fallback)) {
            rawPanels = parseNarration(fallback, { characters });
        } else if (String(fallback).trim()) {
            rawPanels = [{ type: 'explanation', text: String(fallback).trim() }];
        }
    }

    const userDisplayName = resolveUserDisplayName(userChar, characters, userCharLabel);
    const turnNo = turn?.turn ?? turn?.turn_count ?? idx + 1;
    const showHeadActions = onCopyMessage || onDeleteTurn || onRewindTurn || onBranchTurn;

    const wu = (turn.world_update || '').trim();
    if (wu && wu.toLowerCase() !== 'none.' && wu !== '') rawPanels.push({ type: 'world_update', text: wu });

    const CLEAR = ['impact', 'announcement', 'exclamation'];

    return (
        <div className={`manga-page ${characters.length ? 'manga-grounded' : ''}`}>
            {isChStart && (
                <div className="chapter-splash apo">
                    <div className="splash-speed" />
                    <span className="splash-num">Chapter {chN}</span>
                    {currentChName && <h1 className="splash-title">{currentChName}</h1>}
                </div>
            )}
            <div className="page-header">
                <div className="header-left">
                    {chaptersEnabled ? (
                        <>
                            <span className="pg-ch">CH.{chN}</span>
                            {currentChName && <span className="pg-ch-name">: {currentChName}</span>}
                        </>
                    ) : null}
                </div>
                <div className="header-right" style={{ display: 'flex', alignItems: 'center', gap: '0.25rem' }}>
                    {scene ? <span className="pg-s">{scene}</span> : null}
                    <span className="pg-n" title={`Turn ${idx + 1}`}>
                        {String(idx + 1).padStart(2, '0')}
                    </span>
                    {showHeadActions ? (
                        <div className="rt-play-msg__head-actions">
                            {(onCopyMessage || onDeleteTurn) ? (
                                <MessageBubbleActions
                                    disabled={timelineDisabled}
                                    onCopy={
                                        onCopyMessage
                                            ? () => onCopyMessage(
                                                blocksToEditablePlain(aiBlocksFromTurn(turn)) || userActionText,
                                            )
                                            : null
                                    }
                                    onDelete={onDeleteTurn ? () => onDeleteTurn(turnNo) : null}
                                    copyTitle="Copy turn text"
                                    deleteTitle={`Delete turn ${turnNo}`}
                                />
                            ) : null}
                            {(onRewindTurn || onBranchTurn) ? (
                                <TurnTimelineActions
                                    turnNo={turnNo}
                                    disabled={timelineDisabled}
                                    onRewind={onRewindTurn}
                                    onBranch={onBranchTurn}
                                />
                            ) : null}
                        </div>
                    ) : null}
                </div>
            </div>
            <div className="page-rule" />

            <div className="manga-canvas">
                {userActionText && (
                    <div className="manga-user-block">
                        <UserAction text={userActionText} userName={userDisplayName} />
                        {isLatestTurn && messageEdit ? (
                            <PlayMessagePencil
                                role="user"
                                enabled={!!messageEdit.canEditUser}
                                busy={!!messageEdit.busy}
                                turn={turn}
                                characters={characters}
                                userCharacterName={userDisplayName}
                                canonUserInput={String(turn?.user_input ?? userActionText)}
                                userOverrideRef={messageEdit.userOverrideRef}
                                onRegenerateUser={messageEdit.onRegenerateUser}
                                onPatchAiPanels={messageEdit.onPatchAiPanels}
                            />
                        ) : null}
                    </div>
                )}
                {rawPanels.map((p, pi) => {
                    const txtLen = (p.text || '').length;
                    const isSpeech = p.type === 'dialogue' || p.type === 'thought';
                    let sizeClass = 'panel-lg';
                    const roleClass = isSpeech ? 'panel-dialogue panel-entry' : 'panel-narration panel-entry';
                    const smAt = isSpeech ? 180 : 200;
                    const mdAt = isSpeech ? 380 : 480;
                    if (txtLen < smAt) sizeClass = 'panel-sm';
                    else if (txtLen < mdAt) sizeClass = 'panel-md';

                    if (CLEAR.includes(p.type)) sizeClass = 'panel-clear';

                    if (p.type === 'dialogue' || p.type === 'thought') {
                        const spk = p.speaker || '';
                        const portrait =
                            (typeof portraitUrlForSpeaker === 'function' ? portraitUrlForSpeaker(spk) : null) ||
                            portraitMap[spk.toLowerCase()] ||
                            null;
                        return (
                            <div key={pi} className={`panel-wrap ${sizeClass} ${roleClass}`} style={{ animation: 'slideUpFade 0.32s cubic-bezier(0.16, 1, 0.3, 1) forwards', animationDelay: `${pi * 0.03}s`, opacity: 0, willChange: 'transform, opacity' }}>
                                <PortraitUnit data={p} portrait={portrait} side="left" compact={sizeClass === 'panel-sm'} characters={characters} />
                            </div>
                        );
                    }
                    return (
                        <div key={pi} className={`panel-wrap ${sizeClass} ${roleClass}`} style={{ animation: 'slideUpFade 0.32s cubic-bezier(0.16, 1, 0.3, 1) forwards', animationDelay: `${pi * 0.03}s`, opacity: 0, willChange: 'transform, opacity' }}>
                            <Panel data={p} characters={characters} />
                        </div>
                    );
                })}
                {isLatestTurn && messageEdit ? (
                    <div className="manga-ai-anchor">
                        <PlayMessagePencil
                            role="ai"
                            enabled={!!messageEdit.canEditAi}
                            busy={!!messageEdit.busy}
                            turn={turn}
                            characters={characters}
                            userCharacterName={userDisplayName}
                            canonUserInput={String(turn?.user_input ?? '')}
                            userOverrideRef={messageEdit.userOverrideRef}
                            onRegenerateUser={messageEdit.onRegenerateUser}
                            onPatchAiPanels={messageEdit.onPatchAiPanels}
                        />
                    </div>
                ) : null}
            </div>
        </div>
    );
}
