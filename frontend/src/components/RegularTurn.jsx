import { Fragment, useCallback, useEffect, useMemo, useRef, useState } from 'react';
import GroundedText from './GroundedText';
import CharacterHoverTip, { findCharacterByName } from './CharacterHoverTip';
import ProseColored from './ProseColored';
import GhostButton from './ui/GhostButton';
import PrimaryButton from './ui/PrimaryButton';
import { Icons } from './ui/Icons';
import { useSyncUserOverrideRef } from './play/PlayMessagePencil';
import { isImeComposing } from '../utils/imeEvent';
import { aiBlocksFromTurn, blocksToEditablePlain } from '../utils/turnEditing';
import { isPlayerCharacter, resolveUserDisplayName, characterMatchesUserToken } from '../utils/userDisplayName';
import { isCharacterDmSession } from '../utils/streamNarration';
import { expandDialoguePlaceholders } from '../utils/dialoguePlaceholders';
import {
    parsedNarrationToPlayBlocks,
    streamingNarrationToPlayBlocks,
    isMechanicalCommandPanel,
} from '../utils/narrationBlocks';
import { parseUserInputSegments, userBodyForPlay, needsSpaceBetweenSegments } from '../utils/userInputSegments';
import {
    annotateDialogueHeaders,
    expandMixedNarrationBlocks,
    isEchoedPlayerDialogue,
    stripLeadingSpeakerPrefix,
    stripLeakedEngineTags,
    stripOuterDialogueQuotes,
    stripTrailingEchoedUserQuote,
} from '../utils/dialogueDisplay';
import { sanitizeSpeakerName } from '../utils/speakerNames';
import { classifyUserPlayInput } from '../utils/userInputClassify';
import { splitPlayerOoc, stripOocFromDisplayBlocks } from '../utils/ooc';
import { narratorCreditFromTurn } from '../utils/narratorCredit';
import { wrapPair } from '../utils/proseMarkers';
import { usePlayPreferences } from '../context/PlayPreferencesProvider';
import { useNarrowLayout } from '../hooks/useNarrowLayout';
import { useDraftSwipe } from '../hooks/useDraftSwipe';
import PlayChatSpinner from './play/PlayChatSpinner';
import './play/playMessagePencil.css';
import { maybeAutoSpeak, speakingKey, speakTurn, subscribeSpeaking } from '../utils/speakNarration';
import FindText from './play/FindText';
import { SpeakerHigh, Square } from '@phosphor-icons/react';
import MessageBubbleActions from './play/MessageBubbleActions';
import PinMessageButton from './play/PinMessageButton';
import StyleFeedbackButtons from './play/StyleFeedbackButtons';
import RedoNote from './play/RedoNote';
import ReplyCheck from './play/ReplyCheck';
import TurnTimelineActions from './play/TurnTimelineActions';
import {
    aiCardPortraitRole,
    cardPortraitKey,
    clearCardPortraitOverride,
    getCardPortraitOverride,
    loadShowChatPortraits,
    setCardPortraitOverride,
} from '../utils/chatCardPortraits';
import { isWorldCoverAbsent, markWorldCoverAbsent } from '../utils/portraitUrl';

function streamPhaseLabel(phase) {
    switch (phase) {
        case 'dialogue':
            return 'Writing dialogue…';
        case 'finalizing':
            return 'Finishing turn…';
        case 'retry':
            return 'Rewriting…';
        case 'planning':
            return 'Planning the beat…';
        case 'writing':
        default:
            return 'Writing';
    }
}

function isContinuationTurn(turn) {
    return Boolean(turn?.continuation);
}

function isIntroPanel(panel, turn) {
    if (!panel || !turn) return false;
    if (panel.subtype === 'opening' || panel.subtype === 'world_intro') return true;
    const turnNo = Number(turn?.turn);
    if (turnNo === 0 && !String(turn?.user_input || '').trim()) {
        if (panel.type === 'dialogue') {
            const dialogues = (turn?.panels || []).filter((x) => x?.type === 'dialogue');
            if (dialogues.length === 1 && dialogues[0] === panel) return true;
        }
        if (panel.type === 'system' && panel.subtype === 'world_intro') return true;
    }
    return false;
}

function toBlocks(turn, { userLabel = '', worldName = '', characters = [], soleNpcName = '' } = {}) {
    const blocks = [];
    if (!turn) return blocks;
    const userInput = String(turn?.user_input || '').trim();

    const expandText = (text, speaker = '') =>
        expandDialoguePlaceholders(text || '', {
            user: userLabel,
            character: speaker,
            world: worldName,
        });

    const pushNarration = (raw) => {
        const cleaned = stripTrailingEchoedUserQuote(stripLeakedEngineTags(raw || ''), userInput);
        const sub = parsedNarrationToPlayBlocks(cleaned, { characters, userCharacterName: userLabel });
        if (sub.length) blocks.push(...sub);
        else if (cleaned) blocks.push({ kind: 'narration', text: cleaned });
    };

    // While tokens are in flight: format closed `<Name>…</>` spans immediately so
    // wire tags never sit raw until late content_ready. Skip full mixed-prose
    // parsing (`Name: "…"`) so half-open quote lines do not flicker mid-stream.
    if (turn._isStreaming && turn.narration_text) {
        const cleaned = stripTrailingEchoedUserQuote(
            stripLeakedEngineTags(turn.narration_text || ''),
            userInput,
        );
        if (!cleaned) return [];
        const streamed = streamingNarrationToPlayBlocks(cleaned, {
            characters,
            userCharacterName: userLabel,
        });
        return annotateDialogueHeaders(
            mergeAdjacentNarrationBlocks(streamed),
            characters,
            { soleNpcName },
        );
    }

    const panels = turn.panels || [];
    if (panels.length) {
        for (const p of panels) {
            if (p.type === 'user_action') continue;
            if (p.type === 'dialogue') {
                let speaker = sanitizeSpeakerName(p.speaker, characters);
                const rawText = p.text || '';
                if (
                    isEchoedPlayerDialogue(rawText, userInput, {
                        speaker,
                        userCharacterName: userLabel,
                        characters,
                    })
                ) {
                    continue;
                }
                if (speaker && userLabel && speaker.toLowerCase() === userLabel.toLowerCase()) {
                    continue;
                }
                const text = isIntroPanel(p, turn) ? expandText(p.text, speaker) : p.text || '';
                const isPlaceholder = Boolean(p.placeholder) && !String(p.text || '').trim();
                if (isIntroPanel(p, turn)) {
                    pushNarration(text);
                } else {
                    const cleanText = speaker
                        ? stripLeadingSpeakerPrefix(rawText, speaker, characters)
                        : rawText;
                    blocks.push({
                        kind: 'dialogue',
                        speaker,
                        text: isPlaceholder ? '\u2026' : cleanText,
                        framed: true,
                        placeholder: isPlaceholder,
                    });
                }
                continue;
            }
            else if (p.type === 'thought' || p.type === 'action') {
                pushNarration(p.text || '');
            }
            else if (p.type === 'impact' || p.type === 'exclamation') blocks.push({ kind: 'impact', text: p.text || '' });
            else if (p.type === 'system' || p.type === 'sys_event') {
                if (isMechanicalCommandPanel(p)) continue;
                if (p.subtype === 'world_intro' || isIntroPanel(p, turn)) {
                    pushNarration(expandText(p.text));
                    continue;
                }
                blocks.push({
                    kind: 'system',
                    text: p.text || '',
                    ruleBlock: p.subtype === 'rule_block' || !!turn?.blocked,
                    helpBlock: String(p.text || '').startsWith('Commands:'),
                });
            }
            else if (p.type === 'narration' || p.type === 'explanation') {
                pushNarration(p.text || '');
            }
        }
        const expanded = expandMixedNarrationBlocks(blocks, {
            characters,
            userCharacterName: userLabel,
        }).filter((b) => {
            if (b.kind !== 'dialogue') return true;
            return !isEchoedPlayerDialogue(b.text, userInput, {
                speaker: b.speaker,
                userCharacterName: userLabel,
                characters,
            });
        });
        return annotateDialogueHeaders(
            mergeAdjacentNarrationBlocks(expanded),
            characters,
            { soleNpcName },
        );
    }

    if (turn.narration_text) {
        pushNarration(turn.narration_text);
        const expanded = expandMixedNarrationBlocks(blocks, {
            characters,
            userCharacterName: userLabel,
        }).filter((b) => {
            if (b.kind !== 'dialogue') return true;
            return !isEchoedPlayerDialogue(b.text, userInput, {
                speaker: b.speaker,
                userCharacterName: userLabel,
                characters,
            });
        });
        return annotateDialogueHeaders(
            mergeAdjacentNarrationBlocks(expanded),
            characters,
            { soleNpcName },
        );
    }
    return annotateDialogueHeaders(
        mergeAdjacentNarrationBlocks(blocks),
        characters,
        { soleNpcName },
    );
}

/** One paragraph in the bubble — backend splits sentences into separate narration panels. */
function mergeAdjacentNarrationBlocks(blocks) {
    const out = [];
    for (const b of blocks || []) {
        if (b?.kind === 'narration' && out.length && out[out.length - 1]?.kind === 'narration') {
            const prev = out[out.length - 1];
            const glue = prev.text?.endsWith('\n') || b.text?.startsWith('\n') ? '' : ' ';
            prev.text = `${prev.text || ''}${glue}${b.text || ''}`.trim();
            continue;
        }
        out.push(b);
    }
    return out;
}

function Portrait({ speaker, portraitMap, portraitUrlForSpeaker, customUrl = '' }) {
    const l = (speaker || '').trim().toLowerCase();
    const fromCb =
        typeof portraitUrlForSpeaker === 'function' ? portraitUrlForSpeaker(speaker) : null;
    const url = (customUrl && String(customUrl).trim())
        || (fromCb && String(fromCb).trim())
        || portraitMap?.[l]
        || null;
    const [imgState, setImgState] = useState('idle');
    useEffect(() => {
        setImgState('idle');
    }, [url]);
    if (url && imgState !== 'error') {
        return (
            <img
                key={url}
                src={url}
                alt=""
                className="rt-portrait-img"
                decoding="async"
                onLoad={() => setImgState('loaded')}
                onError={() =>
                    setImgState((prev) => (prev === 'loaded' ? prev : 'error'))
                }
            />
        );
    }
    const init = (speaker || '?')
        .split(/\s+/)
        .map((w) => w[0])
        .join('')
        .slice(0, 2)
        .toUpperCase();
    return <span className="rt-portrait-fallback">{init}</span>;
}

export { classifyUserPlayInput } from '../utils/userInputClassify';


function thoughtBodyText(raw) {
    const t = String(raw || '').trim();
    if (t.startsWith("'") && t.endsWith("'") && t.length >= 2) return t;
    return `'${t}'`;
}

function firstAiPortraitSpeaker(blockList) {
    for (const b of blockList || []) {
        if (b.kind === 'dialogue' && (b.speaker || '').trim()) {
            return b.speaker.trim();
        }
        if (b.kind === 'thought' && (b.speaker || '').trim()) return b.speaker.trim();
    }
    return '';
}

function WorldPortrait({ worldPortraitUrl, worldName = '', customUrl = '' }) {
    const url = (customUrl && String(customUrl).trim()) || (worldPortraitUrl && String(worldPortraitUrl).trim()) || '';
    const worldKey = String(worldName || '').trim();
    const [imgState, setImgState] = useState('idle');
    useEffect(() => {
        setImgState('idle');
    }, [url]);
    if (url && imgState !== 'error' && !isWorldCoverAbsent(worldKey)) {
        return (
            <img
                key={url}
                src={url}
                alt=""
                className="rt-portrait-img rt-portrait-img--world"
                decoding="async"
                onLoad={() => setImgState('loaded')}
                onError={() => {
                    if (worldKey) markWorldCoverAbsent(worldKey);
                    setImgState((prev) => (prev === 'loaded' ? prev : 'error'));
                }}
            />
        );
    }
    const label = String(worldName || 'World').trim();
    const init = label
        .split(/\s+/)
        .map((w) => w[0])
        .join('')
        .slice(0, 2)
        .toUpperCase() || 'W';
    return <span className="rt-portrait-fallback rt-portrait-fallback--world">{init}</span>;
}

function PlayAiAvatar({
    portraitMap,
    portraitUrlForSpeaker,
    speaker,
    worldPortraitUrl,
    worldName = '',
    customUrl = '',
    preferWorld = false,
}) {
    if (preferWorld || !(speaker || '').trim()) {
        return (
            <WorldPortrait
                worldPortraitUrl={worldPortraitUrl}
                worldName={worldName}
                customUrl={customUrl}
            />
        );
    }
    return (
        <Portrait
            speaker={speaker}
            portraitMap={portraitMap}
            portraitUrlForSpeaker={portraitUrlForSpeaker}
            customUrl={customUrl}
        />
    );
}

function PlaySpeakerLabel({ speaker, character, variant = 'speaking' }) {
    const cls =
        variant === 'thought'
            ? 'rt-speaker-label rt-speaker-label--thought'
            : 'rt-speaker-label rt-speaker-label--speaking';
    const inner = <span className={cls}>{speaker}:</span>;
    if (character) {
        return <CharacterHoverTip character={character}>{inner}</CharacterHoverTip>;
    }
    return inner;
}

function PlayUserSegment({ seg, inline = false, markers = null, findQuery = '', findActiveStart = null }) {
    const Tag = inline ? 'span' : 'div';
    const wrap = (role, children) => {
        if (role === 'action') return children;
        const { open, close } = wrapPair((markers && markers[role]) || '');
        if (!open && !close) return children;
        return (
            <>
                {open ? <span aria-hidden className="rt-prose-mark">{open}</span> : null}
                {children}
                {close ? <span aria-hidden className="rt-prose-mark">{close}</span> : null}
            </>
        );
    };
    if (seg.type === 'dialogue') {
        const { open, close } = wrapPair((markers && markers.dialogue) || '');
        // Markers re-frame speech; strip leftover outer quotes so we never show "".
        const body = (open || close) ? stripOuterDialogueQuotes(seg.text) : seg.text;
        const shown = findQuery
            ? <FindText text={body} query={findQuery} activeStart={findActiveStart} />
            : body;
        return (
            <Tag className={`rt-play-user-seg rt-play-user-seg--speaking${inline ? ' rt-play-user-seg--inline' : ''}`}>
                <span className="rt-play-dialogue-wrap">
                    {wrap('dialogue', shown)}
                </span>
            </Tag>
        );
    }
    const shown = findQuery
        ? <FindText text={seg.text} query={findQuery} activeStart={findActiveStart} />
        : seg.text;
    if (seg.type === 'thought') {
        return (
            <Tag className={`rt-play-user-seg rt-play-user-seg--thought${inline ? ' rt-play-user-seg--inline' : ''}`}>
                {wrap('thought', shown)}
            </Tag>
        );
    }
    if (seg.type === 'prose_emphasis' || seg.type === 'action_emphasis') {
        return (
            <Tag className={`rt-play-user-seg rt-play-user-seg--action-emphasis${inline ? ' rt-play-user-seg--inline' : ''}`}>
                {wrap('action', shown)}
            </Tag>
        );
    }
    if (seg.type === 'prose' || seg.type === 'action') {
        return (
            <Tag className={`rt-play-user-seg rt-play-user-seg--action${inline ? ' rt-play-user-seg--inline' : ''}`}>
                {wrap('action', shown)}
            </Tag>
        );
    }
    return (
        <Tag className={`rt-play-user-seg rt-play-user-seg--narration${inline ? ' rt-play-user-seg--inline' : ''}`}>
            {wrap('narration', shown)}
        </Tag>
    );
}

export default function RegularTurn({
    turn,
    idx,
    userChar,
    userCharLabel = '',
    loading,
    portraitMap,
    portraitUrlForSpeaker,
    characters = [],
    inPlay = false,
    worldPortraitUrl = '',
    worldName = '',
    chatMode = '',
    messageEdit = null,
    onRewindTurn = null,
    onBranchTurn = null,
    onCopyMessage = null,
    onDeleteTurn = null,
    pinnedMessages = [],
    onTogglePin = null,
    styleFeedbackByTurn = {},
    onRateNarration = null,
    personaId = '',
    timelineDisabled = false,
    sessionId = '',
    portraitScope = '',
    targetCharacterId = '',
    showChatPortraits = true,
    findQuery = '',
    findActive = null,
}) {
    const [portraitRev, setPortraitRev] = useState(0);
    const globalShowPortraits = showChatPortraits && loadShowChatPortraits();

    const userCharName = resolveUserDisplayName(userChar, characters, userCharLabel);
    const isCharacterDm = isCharacterDmSession(chatMode, worldName);
    const isOmniscientWorldPlay =
        !isCharacterDm && String(worldName || '').trim().toLowerCase() !== 'standalone';
    const { proseMarkers } = usePlayPreferences();
    const narrowPlay = useNarrowLayout();

    const portraitSessionKey = String(portraitScope || sessionId || 'local').trim() || 'local';
    const userPortraitKey = cardPortraitKey(portraitSessionKey, idx, 'user');
    const aiPortraitRole = aiCardPortraitRole(isOmniscientWorldPlay);
    const aiPortraitKey = cardPortraitKey(portraitSessionKey, idx, aiPortraitRole);
    const userPortraitOverride = useMemo(
        () => getCardPortraitOverride(userPortraitKey),
        [userPortraitKey, portraitRev],
    );
    const aiPortraitOverride = useMemo(
        () => getCardPortraitOverride(aiPortraitKey),
        [aiPortraitKey, portraitRev],
    );
    const showUserPortrait = globalShowPortraits && !userPortraitOverride?.hidden;
    const showAiPortrait = globalShowPortraits && !aiPortraitOverride?.hidden;

    const bumpPortrait = () => setPortraitRev((n) => n + 1);
    const soleNpcName = useMemo(() => {
        if (!isCharacterDm) return '';
        const rows = characters || [];
        const dmTargetId = String(targetCharacterId || '').trim().toLowerCase();
        if (dmTargetId) {
            const target = rows.find((c) => characterMatchesUserToken(c, dmTargetId));
            if (target?.name) return String(target.name).trim();
        }
        const npc = rows.find((c) => !isPlayerCharacter(c, { userToken: userChar, personaId }));
        return npc?.name ? String(npc.name).trim() : '';
    }, [characters, userChar, personaId, isCharacterDm, targetCharacterId]);
    const rawBlocks = useMemo(
        () => toBlocks(turn, { userLabel: userCharName, worldName, characters, soleNpcName }),
        [turn, userCharName, worldName, characters, soleNpcName],
    );
    const { blocks, ooc: aiOoc } = useMemo(
        () => stripOocFromDisplayBlocks(rawBlocks),
        [rawBlocks],
    );
    const speakKey = String(turn?.turn ?? turn?.turn_count ?? idx);
    const [speakingNow, setSpeakingNow] = useState(speakingKey);
    useEffect(() => subscribeSpeaking(setSpeakingNow), []);
    const speakArmed = useRef(false);
    useEffect(() => {
        if (turn?._isStreaming || turn?._pending) speakArmed.current = true;
    }, [turn?._isStreaming, turn?._pending]);
    useEffect(() => {
        if (!speakArmed.current || !messageEdit?.draftControls?.onContinue) return;
        if (turn?._isStreaming || turn?._pending || !blocks.length) return;
        speakArmed.current = false;
        maybeAutoSpeak(speakKey, blocks).catch(() => {});
    }, [blocks, messageEdit, speakKey, turn?._isStreaming, turn?._pending]);
    const userInput = turn?.user_input || '';
    const { ic: userIcRaw, ooc: userOoc } = useMemo(
        () => splitPlayerOoc(userInput),
        [userInput],
    );

    const userPlayBody = useMemo(
        () => userBodyForPlay(userIcRaw, userCharName, proseMarkers),
        [userIcRaw, userCharName, proseMarkers],
    );
    const userPlaySegments = useMemo(
        () => (inPlay ? parseUserInputSegments(userPlayBody, proseMarkers) : []),
        [inPlay, userPlayBody, proseMarkers],
    );
    const userPlayFlowInline = inPlay && !userPlayBody.includes('\n');
    const userPlayKind = inPlay ? classifyUserPlayInput(userPlayBody) : null;
    const aiHeaderName = isOmniscientWorldPlay
        ? 'Narrator'
        : (firstAiPortraitSpeaker(blocks) || soleNpcName || 'Narrator');
    const isNarratorNarrow = narrowPlay && inPlay && String(aiHeaderName).trim() === 'Narrator';
    const aiAvatarSpeaker = isOmniscientWorldPlay ? '' : (firstAiPortraitSpeaker(blocks) || soleNpcName);

    const [userBubbleEditOpen, setUserBubbleEditOpen] = useState(false);
    const [userBubbleDraft, setUserBubbleDraft] = useState('');
    const userBubbleTextareaRef = useRef(null);

    const closeUserBubbleEdit = useCallback(() => {
        setUserBubbleEditOpen(false);
        setUserBubbleDraft('');
    }, []);

    const [aiBubbleEditOpen, setAiBubbleEditOpen] = useState(false);
    const [aiBubbleDraft, setAiBubbleDraft] = useState('');
    // The draft being checked. Another draft is another reply.
    const [checkedDraft, setCheckedDraft] = useState(null);
    const [redoNoteOpen, setRedoNoteOpen] = useState(false);
    const aiBubbleTextareaRef = useRef(null);
    const draftControls = messageEdit?.draftControls || null;
    const draftSwipe = useDraftSwipe({
        enabled: Boolean(inPlay && narrowPlay && draftControls && !aiBubbleEditOpen),
        busy: Boolean(messageEdit?.busy),
        canPrev: Boolean(draftControls?.onPrev && draftControls.current > 0),
        canNext: Boolean(
            draftControls?.onNext
            && (
                draftControls.nextGenerates
                || draftControls.current < draftControls.total - 1
            )
        ),
        onPrev: draftControls?.onPrev,
        onNext: draftControls?.onNext,
    });

    const closeAiBubbleEdit = useCallback(() => {
        setAiBubbleEditOpen(false);
        setAiBubbleDraft('');
    }, []);

    useSyncUserOverrideRef(
        messageEdit?.userOverrideRef,
        !!messageEdit?.canEditUser && userBubbleEditOpen,
        userBubbleDraft,
        userInput,
    );

    useEffect(() => {
        if (!messageEdit?.canEditUser) closeUserBubbleEdit();
    }, [messageEdit?.canEditUser, closeUserBubbleEdit]);

    useEffect(() => {
        if (!messageEdit?.canEditAi) closeAiBubbleEdit();
    }, [messageEdit?.canEditAi, closeAiBubbleEdit]);

    useEffect(() => {
        const ta = userBubbleEditOpen
            ? userBubbleTextareaRef.current
            : aiBubbleEditOpen
              ? aiBubbleTextareaRef.current
              : null;
        if (!ta) return;
        ta.focus();
        try {
            const len = ta.value.length;
            ta.setSelectionRange(len, len);
        } catch {
            /* ignore */
        }
    }, [userBubbleEditOpen, aiBubbleEditOpen]);

    useEffect(() => {
        if (!userBubbleEditOpen && !aiBubbleEditOpen) return;
        const onKey = (e) => {
            if (e.key !== 'Escape') return;
            if (userBubbleEditOpen) closeUserBubbleEdit();
            if (aiBubbleEditOpen) closeAiBubbleEdit();
        };
        window.addEventListener('keydown', onKey);
        return () => window.removeEventListener('keydown', onKey);
    }, [
        userBubbleEditOpen,
        aiBubbleEditOpen,
        closeUserBubbleEdit,
        closeAiBubbleEdit,
    ]);

    const openUserBubbleEditor = () => {
        closeAiBubbleEdit();
        setUserBubbleDraft(userInput);
        setUserBubbleEditOpen(true);
    };

    const openAiBubbleEditor = () => {
        closeUserBubbleEdit();
        setAiBubbleDraft(blocksToEditablePlain(aiBlocksFromTurn(turn)));
        setAiBubbleEditOpen(true);
    };

    const submitUserBubbleRegen = async () => {
        const trimmed = String(userBubbleDraft ?? '').trim();
        if (!trimmed || messageEdit?.busy) return;
        closeUserBubbleEdit();
        // The reply failed: hand the edited wording back instead of dropping it.
        if (await messageEdit?.onRegenerateUser?.({ user_input: trimmed }) === false) {
            setUserBubbleDraft(trimmed);
            setUserBubbleEditOpen(true);
        }
    };

    const submitAiBubbleSave = async () => {
        const plain = String(aiBubbleDraft ?? '').trim();
        if (!plain || messageEdit?.busy) return;
        const ok = await messageEdit?.onPatchAiPanels?.({ narration_text: plain });
        if (ok) closeAiBubbleEdit();
    };

    const onBubbleEditKeyDown = (e, submit) => {
        if (isImeComposing(e)) return;
        if (e.key === 'Enter' && !e.shiftKey) {
            e.preventDefault();
            void submit();
        }
    };

    const findMark = (part) => (findQuery
        ? {
            findQuery,
            findActiveStart: findActive?.part === part ? findActive.start : null,
        }
        : {});

    const renderAiBlock = (b, i) => {
        const marked = findMark(`block:${i}`);
        if (b.kind === 'impact') {
            return (
                <div key={i} className="rt-impact rt-block rt-block--action rt-block--play">
                    {findQuery ? (
                        <FindText text={b.text} query={findQuery} activeStart={marked.findActiveStart} />
                    ) : (
                        <ProseColored text={`**${b.text}**`} markers={proseMarkers} />
                    )}
                </div>
            );
        }
        if (b.kind === 'system') {
            return (
                <div
                    key={i}
                    className={`rt-system rt-block rt-block--system rt-block--play${b.ruleBlock ? ' rt-system--rule-block' : ''}${b.helpBlock ? ' rt-system--help' : ''}`}
                >
                    {findQuery ? (
                        <FindText text={b.text} query={findQuery} activeStart={marked.findActiveStart} />
                    ) : b.text}
                </div>
            );
        }
        if (b.kind === 'action' || b.kind === 'thought') {
            return (
                <div key={i} className="rt-narration rt-block rt-block--description rt-block--play">
                    <GroundedText text={b.text} characters={characters} as="span" {...marked} />
                </div>
            );
        }
        if (b.kind === 'dialogue') {
            const speaker = b.speaker || '';
            const ch = speaker ? findCharacterByName(characters, speaker) : null;
            const showStripHeader = isOmniscientWorldPlay && speaker && !b.hideDialogueHeader;
            const showInlineSpeaker = !isOmniscientWorldPlay && speaker && !b.hideDialogueHeader;
            const dialogueText = stripOuterDialogueQuotes(
                stripLeadingSpeakerPrefix(b.text, speaker, characters),
            );
            const framed = b.framed !== false;
            return (
                <div
                    key={i}
                    className={`rt-dialogue-row rt-dialogue-row--play-label rt-block rt-block--speaking rt-block--play rt-dialogue-strip${b.hideDialogueHeader ? ' rt-dialogue-row--continued' : ''}`}
                >
                    {showStripHeader && (
                        <div className="rt-dialogue-strip-header">
                            <Portrait
                                speaker={speaker}
                                portraitMap={portraitMap}
                                portraitUrlForSpeaker={portraitUrlForSpeaker}
                            />
                            <PlaySpeakerLabel speaker={speaker} character={ch} variant="speaking" />
                        </div>
                    )}
                    <div className="rt-dialogue-body">
                        {showInlineSpeaker ? (
                            <PlaySpeakerLabel speaker={speaker} character={ch} variant="speaking" />
                        ) : null}
                        <span
                            className={`rt-play-dialogue-wrap${
                                framed ? ' rt-play-dialogue-wrap--framed' : ''
                            }`}
                        >
                            <GroundedText
                                text={dialogueText}
                                characters={characters}
                                as="span"
                                decorateQuotes={!framed}
                                {...marked}
                            />
                        </span>
                    </div>
                </div>
            );
        }
        return (
            <div key={i} className="rt-narration rt-block rt-block--description rt-block--play">
                <GroundedText text={b.text} characters={characters} as="span" {...marked} />
            </div>
        );
    };

    if (inPlay) {
        const continuationTurn = isContinuationTurn(turn);
        const showUser = continuationTurn || !!(userInput || '').trim();
        const errorText = turn?.isError ? String(turn?.text || '').trim() : '';
        const providerError = !errorText ? String(turn?.providerError || '').trim() : '';
        const displayError = errorText || providerError;
        const narratorCredit = inPlay && !displayError ? narratorCreditFromTurn(turn) : '';
        const showAi =
            Boolean(displayError)
            || blocks.length > 0
            || Boolean(aiOoc)
            || !!(turn?._pending && (loading || messageEdit?.busy))
            || Boolean(turn?._isStreaming);
        const isStreamingTurn = Boolean(turn?._isStreaming);
        const rollLine = String(turn?.roll_line || '').trim();
        const streamPhase = turn?._streamPhase;
        const streamStatusLine = String(turn?._streamStatus || '').trim().slice(0, 120);
        const showStreamPhaseTail = isStreamingTurn && blocks.length > 0 && streamPhase && streamPhase !== 'writing' && streamPhase !== 'finalizing';
        const showEmptyStreamSpinner = !displayError && isStreamingTurn && blocks.length === 0;
        const showPendingSpinner = !displayError && !isStreamingTurn && turn?._pending && (loading || messageEdit?.busy);
        const turnNo = turn?.turn ?? turn?.turn_count;
        const draftNo = Number(turn?.active_draft_index) || 0;
        const checking = checkedDraft === draftNo && blocks.length > 0 && !loading && !messageEdit?.busy;
        const aiPinText = blocksToEditablePlain(aiBlocksFromTurn(turn));
        const showTimeline = !errorText && (onRewindTurn || onBranchTurn);
        const showBubbleActions = !displayError && (onCopyMessage || onDeleteTurn);
        const timelineControls = showTimeline ? (
            <TurnTimelineActions
                turnNo={turnNo}
                disabled={timelineDisabled}
                onRewind={onRewindTurn}
                onBranch={onBranchTurn}
            />
        ) : null;
        const bubbleActionProps = (role) => {
            const isWorldCard = role === 'ai' && aiPortraitRole === 'world';
            const key = role === 'user' ? userPortraitKey : aiPortraitKey;
            const override = role === 'user' ? userPortraitOverride : aiPortraitOverride;
            const visible = role === 'user' ? showUserPortrait : showAiPortrait;
            return {
                disabled: timelineDisabled,
                onCopy: onCopyMessage
                    ? () => onCopyMessage(
                        role === 'user'
                            ? userInput
                            : blocksToEditablePlain(aiBlocksFromTurn(turn)),
                    )
                    : null,
                onDelete: onDeleteTurn && turnNo ? () => onDeleteTurn(turnNo) : null,
                copyTitle: role === 'user' ? 'Copy your message' : 'Copy reply',
                deleteTitle: turnNo ? `Delete turn ${turnNo}` : 'Delete turn',
                portraitVisible: visible,
                hasPortraitOverride: Boolean(override?.hidden || override?.customUrl),
                portraitToggleLabel: isWorldCard
                    ? (visible ? 'Hide world image' : 'Show world image')
                    : (visible ? 'Hide portrait' : 'Show portrait'),
                portraitChangeLabel: isWorldCard ? 'Change world image…' : 'Change portrait…',
                portraitResetLabel: isWorldCard ? 'Reset world image' : 'Reset portrait',
                onTogglePortrait: () => {
                    setCardPortraitOverride(key, { hidden: visible });
                    bumpPortrait();
                },
                onChangePortrait: (url) => {
                    setCardPortraitOverride(key, { customUrl: url, hidden: false });
                    bumpPortrait();
                },
                onResetPortrait: () => {
                    clearCardPortraitOverride(key);
                    bumpPortrait();
                },
            };
        };
        const userNameRow = (label) => (
            <div className="rt-play-msg__head">
                <div className="rt-play-msg__name">{label}</div>
                <div className="rt-play-msg__head-actions">
                    {showBubbleActions ? (
                        <MessageBubbleActions {...bubbleActionProps('user')} />
                    ) : null}
                    {timelineControls}
                </div>
            </div>
        );
        const aiNameRow = (label) => (
            <div className="rt-play-msg__head">
                <div className="rt-play-msg__name">{label}</div>
                <div className="rt-play-msg__head-actions">
                    {showBubbleActions ? (
                        <MessageBubbleActions {...bubbleActionProps('ai')} />
                    ) : null}
                    {timelineControls}
                </div>
            </div>
        );
        return (
            <div
                className={`regular-turn regular-turn--play${
                    isOmniscientWorldPlay ? '' : ' regular-turn--play-conversation'
                }`}
            >
                {showUser ? (
                    <div
                        className={`rt-play-msg rt-play-msg--user${showUserPortrait ? '' : ' rt-play-msg--no-avatar'}${
                            narrowPlay ? ' rt-play-msg--user-mobile' : ''
                        }`}
                    >
                        {narrowPlay ? (
                            <div className="rt-play-msg__mobile-strip">
                                {showUserPortrait ? (
                                    <div className="rt-play-msg__avatar" aria-hidden>
                                        <Portrait
                                            speaker={userCharName}
                                            portraitMap={portraitMap}
                                            portraitUrlForSpeaker={portraitUrlForSpeaker}
                                            customUrl={userPortraitOverride?.customUrl}
                                        />
                                    </div>
                                ) : null}
                                <div className="rt-play-msg__name">{userCharName}</div>
                                <div className="rt-play-msg__mobile-strip-actions">
                                    {showBubbleActions ? (
                                        <MessageBubbleActions {...bubbleActionProps('user')} />
                                    ) : null}
                                    {timelineControls}
                                </div>
                            </div>
                        ) : null}
                        {!narrowPlay && showUserPortrait ? (
                            <div className="rt-play-msg__avatar" aria-hidden>
                                <Portrait
                                    speaker={userCharName}
                                    portraitMap={portraitMap}
                                    portraitUrlForSpeaker={portraitUrlForSpeaker}
                                    customUrl={userPortraitOverride?.customUrl}
                                />
                            </div>
                        ) : null}
                        <div className="rt-play-msg__main">
                            {!narrowPlay ? userNameRow(userCharName) : null}
                            <div
                                className={`rt-play-msg__bubble rt-play-msg__bubble--user${
                                    userBubbleEditOpen ? ' rt-play-msg__bubble--user-editor' : ''
                                }`}
                            >
                                {userBubbleEditOpen ? (
                                    <>
                                        <textarea
                                            ref={userBubbleTextareaRef}
                                            className={`rt-play-bubble-edit ${
                                                userPlayKind === 'thought'
                                                    ? 'rt-play-user-body--thought'
                                                    : userPlayKind === 'action'
                                                      ? 'rt-play-user-body--action'
                                                      : ''
                                            }`}
                                            value={userBubbleDraft}
                                            onChange={(e) => setUserBubbleDraft(e.target.value)}
                                            onKeyDown={(e) => onBubbleEditKeyDown(e, submitUserBubbleRegen)}
                                            spellCheck
                                            disabled={!!messageEdit?.busy}
                                            aria-label="Edit your message"
                                            rows={Math.min(14, Math.max(4, String(userBubbleDraft).split('\n').length))}
                                        />
                                        <div className="rt-play-bubble-edit-actions">
                                            <GhostButton
                                                type="button"
                                                className="et-draft-btn et-draft-btn--icon"
                                                disabled={!!messageEdit?.busy}
                                                title="Discard edits"
                                                aria-label="Cancel editing"
                                                onMouseDown={(e) => e.preventDefault()}
                                                onClick={closeUserBubbleEdit}
                                            >
                                                <Icons.X className="et-draft-icon" aria-hidden />
                                            </GhostButton>
                                            <PrimaryButton
                                                type="button"
                                                className="et-msg-pencil__save rt-play-ai-save-btn"
                                                disabled={
                                                    !!messageEdit?.busy || !String(userBubbleDraft).trim()
                                                }
                                                title="Confirm edited message"
                                                aria-label="Confirm edited message"
                                                onMouseDown={(e) => e.preventDefault()}
                                                onClick={submitUserBubbleRegen}
                                            >
                                                <Icons.Check className="et-draft-icon" aria-hidden />
                                            </PrimaryButton>
                                        </div>
                                    </>
                                ) : continuationTurn ? (
                                    <div className="rt-play-continuation-label">Continue scene</div>
                                ) : (
                                    <>
                                        {userPlayBody ? (
                                            <div
                                                className={
                                                    userPlayFlowInline
                                                        ? 'rt-play-user-body rt-play-user-body--flow'
                                                        : 'rt-play-user-mixed'
                                                }
                                            >
                                                {userPlaySegments.map((seg, segIdx) => (
                                                    <Fragment key={segIdx}>
                                                        {segIdx > 0
                                                        && userPlayFlowInline
                                                        && needsSpaceBetweenSegments(
                                                            userPlaySegments[segIdx - 1],
                                                            seg,
                                                        )
                                                            ? ' '
                                                            : null}
                                                        <PlayUserSegment
                                                            seg={seg}
                                                            inline={userPlayFlowInline}
                                                            markers={proseMarkers}
                                                            findQuery={findQuery}
                                                            findActiveStart={
                                                                findActive?.part === `user:${segIdx}`
                                                                    ? findActive.start
                                                                    : null
                                                            }
                                                        />
                                                    </Fragment>
                                                ))}
                                            </div>
                                        ) : userOoc ? (
                                            <div className="rt-play-continuation-label">OOC only</div>
                                        ) : null}
                                        {userOoc ? (
                                            <div
                                                className="rt-play-ooc"
                                                title="Out-of-character directive for this turn"
                                            >
                                                <span className="rt-play-ooc__label">OOC</span>
                                                <span className="rt-play-ooc__text">
                                                    {findQuery ? (
                                                        <FindText
                                                            text={userOoc}
                                                            query={findQuery}
                                                            activeStart={findActive?.part === 'ooc' ? findActive.start : null}
                                                        />
                                                    ) : userOoc}
                                                </span>
                                            </div>
                                        ) : null}
                                    </>
                                )}
                            </div>
                            {(onCopyMessage && String(userInput || '').trim()) || (messageEdit?.canEditUser && !userBubbleEditOpen) || onTogglePin ? (
                                <div className="et-msg-pencil et-msg-pencil--user">
                                    <div className="et-msg-pencil__actions">
                                        <PinMessageButton
                                            turn={turnNo}
                                            role="user"
                                            text={userInput}
                                            pins={pinnedMessages}
                                            busy={!!messageEdit?.busy}
                                            onToggle={onTogglePin}
                                        />
                                        {onCopyMessage && String(userInput || '').trim() ? (
                                            <GhostButton
                                                type="button"
                                                className="et-msg-pencil__btn et-draft-btn et-draft-btn--icon"
                                                disabled={!!messageEdit?.busy}
                                                onMouseDown={(e) => e.preventDefault()}
                                                onClick={() => onCopyMessage(userInput)}
                                                title="Copy your message"
                                                aria-label="Copy your message"
                                            >
                                                <Icons.Copy className="et-draft-icon" aria-hidden />
                                            </GhostButton>
                                        ) : null}
                                        {messageEdit?.canEditUser && !userBubbleEditOpen ? (
                                            <GhostButton
                                                type="button"
                                                className="et-msg-pencil__btn et-draft-btn et-draft-btn--icon"
                                                disabled={!!messageEdit.busy}
                                                onMouseDown={(e) => e.preventDefault()}
                                                onClick={openUserBubbleEditor}
                                                title="Edit your message, then regenerate"
                                                aria-label="Edit your message"
                                            >
                                                <Icons.Edit className="et-draft-icon" aria-hidden />
                                            </GhostButton>
                                        ) : null}
                                    </div>
                                </div>
                            ) : null}
                        </div>
                    </div>
                ) : null}
                {showAi ? (
                    <div
                        className={`rt-play-msg rt-play-msg--ai${showAiPortrait ? '' : ' rt-play-msg--no-avatar'}${
                            isNarratorNarrow ? ' rt-play-msg--narrator-mobile' : ''
                        }${draftSwipe.enabled ? ' rt-play-msg--draft-swipe' : ''}`}
                        {...draftSwipe.bind}
                    >
                        {isNarratorNarrow ? (
                            <div className="rt-play-msg__mobile-strip">
                                {showAiPortrait ? (
                                    <div className="rt-play-msg__avatar" aria-hidden>
                                        <PlayAiAvatar
                                            portraitMap={portraitMap}
                                            portraitUrlForSpeaker={portraitUrlForSpeaker}
                                            speaker={aiAvatarSpeaker}
                                            worldPortraitUrl={worldPortraitUrl}
                                            worldName={worldName}
                                            customUrl={aiPortraitOverride?.customUrl}
                                            preferWorld={isOmniscientWorldPlay}
                                        />
                                    </div>
                                ) : null}
                                <div className="rt-play-msg__name">{aiHeaderName}</div>
                                <div className="rt-play-msg__mobile-strip-actions">
                                    {showBubbleActions ? (
                                        <MessageBubbleActions {...bubbleActionProps('ai')} />
                                    ) : null}
                                    {timelineControls}
                                </div>
                            </div>
                        ) : null}
                        {!isNarratorNarrow && showAiPortrait ? (
                            <div className="rt-play-msg__avatar" aria-hidden>
                                <PlayAiAvatar
                                    portraitMap={portraitMap}
                                    portraitUrlForSpeaker={portraitUrlForSpeaker}
                                    speaker={aiAvatarSpeaker}
                                    worldPortraitUrl={worldPortraitUrl}
                                    worldName={worldName}
                                    customUrl={aiPortraitOverride?.customUrl}
                                    preferWorld={isOmniscientWorldPlay}
                                />
                            </div>
                        ) : null}
                        <div className="rt-play-msg__main">
                            {!isNarratorNarrow ? aiNameRow(aiHeaderName) : null}
                            <div
                                className={`rt-play-msg__bubble rt-play-msg__bubble--ai${
                                    aiBubbleEditOpen ? ' rt-play-msg__bubble--ai-editor' : ''
                                }`}
                            >
                                {aiBubbleEditOpen ? (
                                    <>
                                        <textarea
                                            ref={aiBubbleTextareaRef}
                                            className="rt-play-bubble-edit"
                                            value={aiBubbleDraft}
                                            onChange={(e) => setAiBubbleDraft(e.target.value)}
                                            onKeyDown={(e) => onBubbleEditKeyDown(e, submitAiBubbleSave)}
                                            spellCheck
                                            disabled={!!messageEdit?.busy}
                                            aria-label="Edit assistant reply"
                                            rows={Math.min(16, Math.max(4, String(aiBubbleDraft).split('\n').length))}
                                        />
                                        <div className="rt-play-bubble-edit-actions">
                                            <GhostButton
                                                type="button"
                                                className="et-draft-btn et-draft-btn--icon"
                                                disabled={!!messageEdit?.busy}
                                                title="Discard edits"
                                                aria-label="Cancel editing"
                                                onMouseDown={(e) => e.preventDefault()}
                                                onClick={closeAiBubbleEdit}
                                            >
                                                <Icons.X className="et-draft-icon" aria-hidden />
                                            </GhostButton>
                                            <PrimaryButton
                                                type="button"
                                                className="et-msg-pencil__save rt-play-ai-save-btn"
                                                disabled={!!messageEdit?.busy || !String(aiBubbleDraft).trim()}
                                                title="Save edited reply"
                                                aria-label="Save edited reply"
                                                onMouseDown={(e) => e.preventDefault()}
                                                onClick={submitAiBubbleSave}
                                            >
                                                <Icons.Check className="et-draft-icon" aria-hidden />
                                            </PrimaryButton>
                                        </div>
                                    </>
                                ) : (
                                    <>
                                        {rollLine && !displayError ? <p className="et-roll-line">{rollLine}</p> : null}
                                        <div className="rt-blocks rt-blocks--ai-bubble">
                                            {displayError ? (
                                                <div className="rt-system rt-block rt-block--play rt-play-error" role="alert">
                                                    {displayError}
                                                    <div className="rt-play-error-hint">
                                                        Use Regenerate after checking Models &amp; API keys.
                                                    </div>
                                                </div>
                                            ) : blocks.length > 0
                                                ? (
                                                    <>
                                                        {blocks.map(renderAiBlock)}
                                                        {showStreamPhaseTail ? (
                                                            <div className="rt-stream-phase">
                                                                <PlayChatSpinner
                                                                    label={streamPhaseLabel(streamPhase)}
                                                                    showLabel
                                                                />
                                                                {streamStatusLine ? (
                                                                    <span className="rt-stream-status">{streamStatusLine}</span>
                                                                ) : null}
                                                            </div>
                                                        ) : null}
                                                    </>
                                                )
                                                : showEmptyStreamSpinner || showPendingSpinner
                                                  ? (
                                                      <PlayChatSpinner
                                                          label={streamPhaseLabel(streamPhase || 'writing')}
                                                          showLabel
                                                      />
                                                  )
                                                  : null}
                                        </div>
                                        {!displayError && aiOoc ? (
                                            <div
                                                className="rt-play-ooc"
                                                title="Out-of-character note from the narrator"
                                            >
                                                <span className="rt-play-ooc__label">OOC</span>
                                                <span className="rt-play-ooc__text">
                                                    {findQuery ? (
                                                        <FindText
                                                            text={aiOoc}
                                                            query={findQuery}
                                                            activeStart={findActive?.part === 'ai-ooc' ? findActive.start : null}
                                                        />
                                                    ) : aiOoc}
                                                </span>
                                            </div>
                                        ) : null}
                                    </>
                                )}
                            </div>
                            {narratorCredit ? (
                                <p className="rt-narrator-credit">{narratorCredit}</p>
                            ) : null}
                            {String(turn?.scene_plan || '').trim() && !displayError ? (
                                <details className="et-scene-plan">
                                    <summary>Scene plan</summary>
                                    <p>{String(turn.scene_plan).trim()}</p>
                                </details>
                            ) : null}
                            {messageEdit?.draftControls || messageEdit?.canEditAi || (!displayError && (onTogglePin || onRateNarration) && (blocks.length > 0 || String(aiPinText || '').trim())) ? (
                                <div className="et-msg-pencil et-msg-pencil--ai">
                                    {messageEdit?.draftControls && (
                                        <div className="et-draft-bar et-draft-bar--inline" aria-label="Draft controls">
                                            {messageEdit.draftControls.onFirst ? (
                                            <GhostButton
                                                type="button"
                                                className="et-draft-btn et-draft-btn--icon"
                                                onClick={messageEdit.draftControls.onFirst}
                                                disabled={messageEdit.busy || messageEdit.draftControls.current <= 0}
                                                aria-label="First draft"
                                            >
                                                <Icons.ChevronsLeft className="et-draft-icon" aria-hidden />
                                            </GhostButton>
                                            ) : null}
                                            {messageEdit.draftControls.onPrev ? (
                                            <GhostButton
                                                type="button"
                                                className="et-draft-btn et-draft-btn--icon"
                                                onClick={messageEdit.draftControls.onPrev}
                                                disabled={messageEdit.busy || messageEdit.draftControls.current <= 0}
                                                aria-label="Previous draft"
                                            >
                                                <Icons.ChevronLeft className="et-draft-icon" aria-hidden />
                                            </GhostButton>
                                            ) : null}
                                            {messageEdit.draftControls.onPrev || messageEdit.draftControls.onNext ? (
                                            <span className="et-draft-counter" aria-live="polite">
                                                {messageEdit.draftControls.current + 1} / {messageEdit.draftControls.total}
                                            </span>
                                            ) : null}
                                            {messageEdit.draftControls.onNext ? (
                                            <GhostButton
                                                type="button"
                                                className="et-draft-btn et-draft-btn--icon"
                                                onClick={messageEdit.draftControls.onNext}
                                                disabled={
                                                    messageEdit.busy
                                                    || !messageEdit.draftControls.onNext
                                                    || (
                                                        !messageEdit.draftControls.nextGenerates
                                                        && messageEdit.draftControls.current >= messageEdit.draftControls.total - 1
                                                    )
                                                }
                                                aria-label={messageEdit.draftControls.nextGenerates ? 'New take' : 'Next draft'}
                                            >
                                                <Icons.ChevronRight className="et-draft-icon" aria-hidden />
                                            </GhostButton>
                                            ) : null}
                                            {messageEdit.draftControls.onLast ? (
                                            <GhostButton
                                                type="button"
                                                className="et-draft-btn et-draft-btn--icon"
                                                onClick={messageEdit.draftControls.onLast}
                                                disabled={
                                                    messageEdit.busy
                                                    || messageEdit.draftControls.current >= messageEdit.draftControls.total - 1
                                                }
                                                aria-label="Last draft"
                                            >
                                                <Icons.ChevronsRight className="et-draft-icon" aria-hidden />
                                            </GhostButton>
                                            ) : null}
                                            <GhostButton
                                                type="button"
                                                className="et-draft-btn et-draft-btn--icon et-draft-regen"
                                                onMouseDown={(e) => e.preventDefault()}
                                                onClick={messageEdit.draftControls.onRegen}
                                                disabled={messageEdit.busy || !messageEdit.draftControls.onRegen}
                                                aria-label="Regenerate response"
                                            >
                                                <Icons.RegenerateLoop
                                                    className={`et-draft-icon${messageEdit.busy ? ' et-draft-icon--spin' : ''}`}
                                                    aria-hidden
                                                />
                                            </GhostButton>
                                            {messageEdit.draftControls.onRegenWithNote ? (
                                                <GhostButton
                                                    type="button"
                                                    className="et-draft-btn et-draft-btn--icon"
                                                    onClick={() => setRedoNoteOpen((open) => !open)}
                                                    disabled={messageEdit.busy}
                                                    title="Redo this reply and say what to change"
                                                    aria-label="Redo with a note"
                                                    aria-expanded={redoNoteOpen}
                                                >
                                                    <Icons.RedoNote className="et-draft-icon" aria-hidden />
                                                </GhostButton>
                                            ) : null}
                                            {messageEdit.draftControls.onContinue ? (
                                                <GhostButton
                                                    type="button"
                                                    className="et-draft-btn et-draft-btn--icon et-draft-continue"
                                                    onClick={messageEdit.draftControls.onContinue}
                                                    disabled={messageEdit.busy}
                                                    title="Advance narration without a player action"
                                                    aria-label="Continue scene"
                                                >
                                                    <Icons.FastForward className="et-draft-icon" aria-hidden />
                                                </GhostButton>
                                            ) : null}
                                        </div>
                                    )}
                                    {(onCopyMessage && blocks.length > 0) || (messageEdit?.canEditAi && !aiBubbleEditOpen) || blocks.length > 0 || onTogglePin || onRateNarration ? (
                                    <div className="et-msg-pencil__actions">
                                        <PinMessageButton
                                            turn={turnNo}
                                            role="narrator"
                                            text={aiPinText}
                                            pins={pinnedMessages}
                                            busy={!!messageEdit?.busy}
                                            onToggle={onTogglePin}
                                        />
                                        <StyleFeedbackButtons
                                            turn={turnNo}
                                            hasNarration={Boolean(String(aiPinText || '').trim())}
                                            busy={!!loading || !!messageEdit?.busy}
                                            sentiment={styleFeedbackByTurn?.[turnNo] || null}
                                            onRate={onRateNarration}
                                        />
                                        {onCopyMessage && blocks.length > 0 ? (
                                            <GhostButton
                                                type="button"
                                                className="et-msg-pencil__btn et-draft-btn et-draft-btn--icon"
                                                disabled={!!messageEdit?.busy}
                                                onMouseDown={(e) => e.preventDefault()}
                                                onClick={() => onCopyMessage(
                                                    blocksToEditablePlain(aiBlocksFromTurn(turn)),
                                                )}
                                                title="Copy reply"
                                                aria-label="Copy reply"
                                            >
                                                <Icons.Copy className="et-draft-icon" aria-hidden />
                                            </GhostButton>
                                        ) : null}
                                        {blocks.length > 0 ? (
                                            <GhostButton
                                                type="button"
                                                className="et-msg-pencil__btn et-draft-btn et-draft-btn--icon"
                                                disabled={!!messageEdit?.busy}
                                                onMouseDown={(e) => e.preventDefault()}
                                                onClick={() => {
                                                    speakTurn(blocks, speakKey).catch(() => {});
                                                }}
                                                title={speakingNow === speakKey ? 'Stop speaking' : 'Speak reply'}
                                                aria-label={speakingNow === speakKey ? 'Stop speaking' : 'Speak reply'}
                                                aria-pressed={speakingNow === speakKey}
                                            >
                                                {speakingNow === speakKey
                                                    ? <Square size={14} weight="fill" className="et-draft-icon" aria-hidden />
                                                    : <SpeakerHigh size={16} weight="bold" className="et-draft-icon" aria-hidden />}
                                            </GhostButton>
                                        ) : null}
                                        {blocks.length > 0 && turnNo > 1 ? (
                                            <GhostButton
                                                type="button"
                                                className="et-msg-pencil__btn et-draft-btn et-draft-btn--icon"
                                                disabled={!!loading || !!messageEdit?.busy}
                                                onMouseDown={(e) => e.preventDefault()}
                                                onClick={() => setCheckedDraft(checking ? null : draftNo)}
                                                title={checking ? 'Close the check' : 'Is this right? Check it against memory'}
                                                aria-label={checking ? 'Close the memory check' : 'Check this reply against memory'}
                                                aria-pressed={checking}
                                            >
                                                <Icons.CheckCircle className="et-draft-icon" aria-hidden />
                                            </GhostButton>
                                        ) : null}
                                        {messageEdit?.canEditAi && !aiBubbleEditOpen ? (
                                            <GhostButton
                                                type="button"
                                                className="et-msg-pencil__btn et-draft-btn et-draft-btn--icon"
                                                disabled={!!messageEdit.busy}
                                                onMouseDown={(e) => e.preventDefault()}
                                                onClick={openAiBubbleEditor}
                                                title="Edit assistant reply"
                                                aria-label="Edit assistant reply"
                                            >
                                                <Icons.Edit className="et-draft-icon" aria-hidden />
                                            </GhostButton>
                                        ) : null}
                                    </div>
                                    ) : null}
                                </div>
                            ) : null}
                            {redoNoteOpen && messageEdit?.draftControls?.onRegenWithNote && !messageEdit.busy ? (
                                <RedoNote
                                    onRedo={(note) => { setRedoNoteOpen(false); messageEdit.draftControls.onRegenWithNote(note); }}
                                    onCancel={() => setRedoNoteOpen(false)}
                                />
                            ) : null}
                            {checking ? <ReplyCheck turnNo={turnNo} /> : null}
                        </div>
                    </div>
                ) : null}
            </div>
        );
    }

    return (
        <div className="regular-turn">
            <div className="rt-turn-label">TURN {idx + 1}</div>

            <div className="rt-turn-card">
                {!!userInput && (
                    <div className="rt-user-line">
                        <strong>{userCharName}:</strong> <ProseColored text={userInput} markers={proseMarkers} />
                    </div>
                )}

                <div className="rt-blocks">
                    {blocks.map((b, i) => {
                        if (b.kind === 'impact') {
                            return (
                                <div key={i} className="rt-impact rt-block rt-block--action">
                                    <ProseColored text={`**${b.text}**`} markers={proseMarkers} />
                                </div>
                            );
                        }
                        if (b.kind === 'system') {
                            return (
                                <div
                                    key={i}
                                    className={`rt-system rt-block rt-block--system${b.ruleBlock ? ' rt-system--rule-block' : ''}${b.helpBlock ? ' rt-system--help' : ''}`}
                                >
                                    {b.text}
                                </div>
                            );
                        }
                        if (b.kind === 'dialogue') {
                            const ch = findCharacterByName(characters, b.speaker);
                            const showHeader = isOmniscientWorldPlay && b.speaker && !b.hideDialogueHeader;
                            const ident = showHeader ? (
                                <div className="rt-dialogue-strip-header">
                                    <Portrait
                                        speaker={b.speaker}
                                        portraitMap={portraitMap}
                                        portraitUrlForSpeaker={portraitUrlForSpeaker}
                                    />
                                    <span className="rt-dialogue-speaker">{b.speaker}</span>
                                </div>
                            ) : null;
                            return (
                                <div key={i} className="rt-dialogue-strip">
                                    {ident && (ch ? <CharacterHoverTip character={ch}>{ident}</CharacterHoverTip> : ident)}
                                    <div className="rt-dialogue-body">
                                        <GroundedText text={b.text} characters={characters} as="span" />
                                    </div>
                                </div>
                            );
                        }
                        if (b.kind === 'thought') {
                            const ch = b.speaker ? findCharacterByName(characters, b.speaker) : null;
                            const ident = b.speaker ? (
                                <div className="rt-thought-ident">
                                <Portrait
                                    speaker={b.speaker}
                                    portraitMap={portraitMap}
                                    portraitUrlForSpeaker={portraitUrlForSpeaker}
                                />
                                <span className="rt-thought-speaker">{b.speaker}</span>
                                </div>
                            ) : null;
                            return (
                                <div
                                    key={i}
                                    className={`rt-thought-row rt-block rt-block--thought ${b.speaker ? 'rt-thought-row--with-speaker' : ''}`}
                                >
                                    {b.speaker ? (
                                        ch ? (
                                            <CharacterHoverTip character={ch}>{ident}</CharacterHoverTip>
                                        ) : (
                                            ident
                                        )
                                    ) : null}
                                    <div className="rt-thought-body">
                                        <ProseColored text={thoughtBodyText(b.text)} markers={proseMarkers} />
                                    </div>
                                </div>
                            );
                        }
                        return (
                            <div key={i} className="rt-narration rt-block rt-block--description">
                                <GroundedText text={b.text} characters={characters} as="span" />
                            </div>
                        );
                    })}
                </div>
            </div>
        </div>
    );
}
