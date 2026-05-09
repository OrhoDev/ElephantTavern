import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import GroundedText from './GroundedText';
import CharacterHoverTip, { findCharacterByName } from './CharacterHoverTip';
import ProseColored from './ProseColored';
import GhostButton from './ui/GhostButton';
import PrimaryButton from './ui/PrimaryButton';
import { Icons } from './ui/Icons';
import { useSyncUserOverrideRef } from './play/PlayMessagePencil';
import { aiBlocksFromTurn, blocksToEditablePlain, plainToPanels } from '../utils/turnEditing';
import './play/playMessagePencil.css';

/** Same rules as PlayChatChrome: match roster row to session `userChar` (id or display name). */
function characterIsSessionUser(c, userToken) {
    const ut = String(userToken ?? '').trim().toLowerCase();
    if (!ut) return false;
    const cid = String(c?.character_id ?? c?.char_key ?? '')
        .trim()
        .toLowerCase();
    if (cid && cid === ut) return true;
    const name = String(c?.name ?? '')
        .trim()
        .toLowerCase();
    if (!name) return false;
    if (name === ut) return true;
    if (ut.includes(name) || name.includes(ut)) return true;
    return false;
}

function toBlocks(turn) {
    const blocks = [];
    if (!turn) return blocks;

    const panels = turn.panels || [];
    if (panels.length) {
        for (const p of panels) {
            if (p.type === 'user_action') continue;
            if (p.type === 'dialogue') blocks.push({ kind: 'dialogue', speaker: p.speaker || 'NPC', text: p.text || '' });
            else if (p.type === 'thought') blocks.push({ kind: 'thought', speaker: p.speaker || null, text: p.text || '' });
            else if (p.type === 'impact' || p.type === 'exclamation') blocks.push({ kind: 'impact', text: p.text || '' });
            else if (p.type === 'system' || p.type === 'sys_event')
                blocks.push({
                    kind: 'system',
                    text: p.text || '',
                    ruleBlock: p.subtype === 'rule_block' || !!turn?.blocked,
                });
            else if (p.type === 'narration' || p.type === 'explanation') blocks.push({ kind: 'narration', text: p.text || '' });
        }
        return blocks;
    }

    if (turn.narration_text) {
        turn.narration_text
            .split('\n')
            .map((s) => s.trim())
            .filter(Boolean)
            .forEach((line) => {
                blocks.push({ kind: 'narration', text: line });
            });
    }
    return blocks;
}

function Portrait({ speaker, portraitMap, portraitUrlForSpeaker }) {
    const l = (speaker || '').trim().toLowerCase();
    const fromCb =
        typeof portraitUrlForSpeaker === 'function' ? portraitUrlForSpeaker(speaker) : null;
    const url = (fromCb && String(fromCb).trim()) || portraitMap?.[l] || null;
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
                    setImgState((prev) => {
                        // Ignore late/stale errors after an image already rendered once.
                        if (prev === 'loaded') return prev;
                        return 'error';
                    })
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

/** User line intent in play: mirrors AI block types. */
export function classifyUserPlayInput(raw) {
    const t = String(raw || '').trim();
    if (!t) return 'description';
    if (t.startsWith('//')) return 'description';
    if (t.startsWith('**') && t.endsWith('**') && t.length >= 4) return 'action';
    if (t.startsWith("'") && t.endsWith("'") && t.length >= 2) return 'thought';
    if ((t.startsWith('"') && t.endsWith('"') && t.length >= 2) || (t.startsWith('\u201c') && t.endsWith('\u201d')))
        return 'speaking';
    return 'description';
}

function descriptionBodyFromUser(raw) {
    let t = String(raw || '').trim();
    if (t.startsWith('//')) t = t.slice(2).trim();
    return t;
}

function thoughtBodyText(raw) {
    const t = String(raw || '').trim();
    if (t.startsWith("'") && t.endsWith("'") && t.length >= 2) return t;
    return `'${t}'`;
}

function firstAiPortraitSpeaker(blockList) {
    for (const b of blockList || []) {
        if (b.kind === 'dialogue' && (b.speaker || '').trim()) return b.speaker.trim();
        if (b.kind === 'thought' && (b.speaker || '').trim()) return b.speaker.trim();
    }
    return '';
}

function PlayAiAvatar({ portraitMap, portraitUrlForSpeaker, speaker, worldPortraitUrl }) {
    const [coverFailed, setCoverFailed] = useState(false);
    if ((speaker || '').trim()) {
        return (
            <Portrait speaker={speaker} portraitMap={portraitMap} portraitUrlForSpeaker={portraitUrlForSpeaker} />
        );
    }
    if (worldPortraitUrl && !coverFailed) {
        return (
            <img
                src={worldPortraitUrl}
                alt=""
                className="rt-portrait-img"
                onError={() => setCoverFailed(true)}
            />
        );
    }
    return (
        <span className="rt-portrait-fallback" aria-hidden>
            ✦
        </span>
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

function streamBlocks(blocks, totalLen) {
    let budget = totalLen;
    const finalBlocks = [];
    for (const b of blocks) {
        if (budget <= 0) break;
        if (b.text.length <= budget) {
            finalBlocks.push(b);
            budget -= b.text.length;
        } else {
            finalBlocks.push({ ...b, text: b.text.slice(0, budget) });
            break;
        }
    }
    return finalBlocks;
}

export default function RegularTurn({
    turn,
    idx,
    userChar,
    loading,
    portraitMap,
    portraitUrlForSpeaker,
    characters = [],
    inPlay = false,
    isLatest = false,
    worldPortraitUrl = '',
    /** When not `standalone`, play is an authored world: label omniscient bundle as Narrator. Character DMs use `standalone`. */
    worldName = '',
    /** Latest-turn only: inline pencil editors under user / AI bubbles. */
    messageEdit = null,
}) {
    const blocks = useMemo(() => toBlocks(turn), [turn]);
    const userInput = turn?.user_input || '';

    const isOmniscientWorldPlay = String(worldName || '').trim().toLowerCase() !== 'standalone';
    const soleNpcName = useMemo(() => {
        const roster = (characters || []).filter((c) => !characterIsSessionUser(c, userChar));
        if (roster.length !== 1) return '';
        return String(roster[0]?.name || '').trim();
    }, [characters, userChar]);

    const totalChars = useMemo(() => blocks.reduce((acc, b) => acc + (b.text?.length || 0), 0), [blocks]);
    const [revealed, setRevealed] = useState(isLatest && !loading ? 0 : totalChars);

    useEffect(() => {
        if (isLatest && !loading && revealed < totalChars) {
            const chunk = Math.max(1, Math.floor(totalChars / 90));
            const t = setInterval(() => {
                setRevealed((v) => {
                    const next = v + chunk;
                    if (next >= totalChars) {
                        clearInterval(t);
                        return totalChars;
                    }
                    return next;
                });
            }, 10);
            return () => clearInterval(t);
        } else if (!isLatest || loading) {
            setRevealed(totalChars);
        }
    }, [isLatest, loading, revealed, totalChars]);

    const displayBlocks = isLatest && !loading && revealed < totalChars ? streamBlocks(blocks, revealed) : blocks;
    const userPlayKind = inPlay ? classifyUserPlayInput(userInput) : null;
    const userCharName = userChar || 'You';
    const aiFaceSpeaker = useMemo(() => firstAiPortraitSpeaker(displayBlocks), [displayBlocks]);
    const aiHeaderName =
        aiFaceSpeaker ||
        (isOmniscientWorldPlay ? 'Narrator' : soleNpcName || 'Narrator');
    const aiAvatarSpeaker =
        aiFaceSpeaker || (isOmniscientWorldPlay ? '' : soleNpcName);

    const [userBubbleEditOpen, setUserBubbleEditOpen] = useState(false);
    const [userBubbleDraft, setUserBubbleDraft] = useState('');
    const userBubbleTextareaRef = useRef(null);

    const closeUserBubbleEdit = useCallback(() => {
        setUserBubbleEditOpen(false);
        setUserBubbleDraft('');
    }, []);

    const [aiBubbleEditOpen, setAiBubbleEditOpen] = useState(false);
    const [aiBubbleDraft, setAiBubbleDraft] = useState('');
    const aiBubbleTextareaRef = useRef(null);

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
        await messageEdit?.onRegenerateUser?.({ user_input: trimmed });
        closeUserBubbleEdit();
    };

    const submitAiBubbleSave = async () => {
        const panels = plainToPanels(aiBubbleDraft);
        if (!panels.length || messageEdit?.busy) return;
        await messageEdit?.onPatchAiPanels?.({ panels });
        closeAiBubbleEdit();
    };

    const renderAiBlock = (b, i) => {
        if (b.kind === 'impact') {
            return (
                <div key={i} className="rt-impact rt-block rt-block--action rt-block--play">
                    <ProseColored text={`**${b.text}**`} />
                </div>
            );
        }
        if (b.kind === 'system') {
            return (
                <div
                    key={i}
                    className={`rt-system rt-block rt-block--system rt-block--play${b.ruleBlock ? ' rt-system--rule-block' : ''}`}
                >
                    {b.text}
                </div>
            );
        }
        if (b.kind === 'dialogue') {
            const ch = findCharacterByName(characters, b.speaker);
            return (
                <div
                    key={i}
                    className="rt-dialogue-row rt-dialogue-row--play-label rt-block rt-block--speaking rt-block--play rt-dialogue-strip"
                >
                    <PlaySpeakerLabel speaker={b.speaker} character={ch} variant="speaking" />
                    <div className="rt-dialogue-body">
                        <span className="rt-play-dialogue-wrap rt-play-dialogue-wrap--framed">
                            <GroundedText text={b.text} characters={characters} as="span" />
                        </span>
                    </div>
                </div>
            );
        }
        if (b.kind === 'thought') {
            const ch = b.speaker ? findCharacterByName(characters, b.speaker) : null;
            return (
                <div
                    key={i}
                    className={`rt-thought-row rt-thought-row--play-label rt-block rt-block--thought rt-block--play${
                        b.speaker ? ' rt-thought-row--with-speaker' : ''
                    }`}
                >
                    {b.speaker ? <PlaySpeakerLabel speaker={b.speaker} character={ch} variant="thought" /> : null}
                    <div className="rt-thought-body">
                        <ProseColored text={thoughtBodyText(b.text)} />
                    </div>
                </div>
            );
        }
        return (
            <div key={i} className="rt-narration rt-block rt-block--description rt-block--play">
                <GroundedText text={b.text} characters={characters} as="span" />
            </div>
        );
    };

    if (inPlay) {
        const showUser = !!(userInput || '').trim();
        const showAi = displayBlocks.length > 0 || (loading && isLatest);
        return (
            <div
                className={`regular-turn regular-turn--play${
                    isOmniscientWorldPlay ? '' : ' regular-turn--play-conversation'
                }`}
            >
                {showUser ? (
                    <div className="rt-play-msg rt-play-msg--user">
                        <div className="rt-play-msg__avatar" aria-hidden>
                            <Portrait
                                speaker={userCharName}
                                portraitMap={portraitMap}
                                portraitUrlForSpeaker={portraitUrlForSpeaker}
                            />
                        </div>
                        <div className="rt-play-msg__main">
                            <div className="rt-play-msg__name">{userCharName}</div>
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
                                            spellCheck
                                            disabled={!!messageEdit?.busy}
                                            aria-label="Edit your message"
                                            rows={Math.min(14, Math.max(2, String(userBubbleDraft).split('\n').length))}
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
                                            <GhostButton
                                                type="button"
                                                className="et-draft-btn et-draft-btn--icon et-draft-regen"
                                                disabled={
                                                    !!messageEdit?.busy || !String(userBubbleDraft).trim()
                                                }
                                                title="Regenerate with edited message"
                                                aria-label="Regenerate with edited message"
                                                onMouseDown={(e) => e.preventDefault()}
                                                onClick={submitUserBubbleRegen}
                                            >
                                                <Icons.RegenerateLoop className="et-draft-icon" aria-hidden />
                                            </GhostButton>
                                        </div>
                                    </>
                                ) : (
                                    <>
                                        {userPlayKind === 'speaking' && (
                                            <div className="rt-play-user-body rt-play-user-body--speaking">
                                                <span className="rt-play-dialogue-wrap rt-play-dialogue-wrap--user-lines">
                                                    <GroundedText text={userInput} characters={characters} as="span" />
                                                </span>
                                            </div>
                                        )}
                                        {userPlayKind === 'thought' && (
                                            <div className="rt-play-user-body rt-play-user-body--thought">
                                                <ProseColored text={thoughtBodyText(userInput)} />
                                            </div>
                                        )}
                                        {userPlayKind === 'action' && (
                                            <div className="rt-play-user-body rt-play-user-body--action">
                                                <ProseColored text={userInput.trim()} />
                                            </div>
                                        )}
                                        {userPlayKind === 'description' && (
                                            <div className="rt-play-user-body rt-play-user-body--description">
                                                <GroundedText
                                                    text={descriptionBodyFromUser(userInput)}
                                                    characters={characters}
                                                    as="span"
                                                />
                                            </div>
                                        )}
                                    </>
                                )}
                            </div>
                            {messageEdit?.canEditUser && !userBubbleEditOpen ? (
                                <div className="et-msg-pencil et-msg-pencil--user">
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
                                </div>
                            ) : null}
                        </div>
                    </div>
                ) : null}
                {showAi ? (
                    <div className="rt-play-msg rt-play-msg--ai">
                        <div className="rt-play-msg__avatar" aria-hidden>
                            <PlayAiAvatar
                                portraitMap={portraitMap}
                                portraitUrlForSpeaker={portraitUrlForSpeaker}
                                speaker={aiAvatarSpeaker}
                                worldPortraitUrl={worldPortraitUrl}
                            />
                        </div>
                        <div className="rt-play-msg__main">
                            <div className="rt-play-msg__name">{aiHeaderName}</div>
                            <div
                                className={`rt-play-msg__bubble rt-play-msg__bubble--ai${
                                    aiBubbleEditOpen ? ' rt-play-msg__bubble--ai-editor' : ''
                                }`}
                            >
                                {aiBubbleEditOpen ? (
                                    <>
                                        <p className="et-msg-pencil__hint rt-play-ai-edit-hint">
                                            Paragraphs → narration;{' '}
                                            <code>Name: &quot;…&quot;</code> → dialogue.
                                        </p>
                                        <textarea
                                            ref={aiBubbleTextareaRef}
                                            className="rt-play-bubble-edit"
                                            value={aiBubbleDraft}
                                            onChange={(e) => setAiBubbleDraft(e.target.value)}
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
                                                onMouseDown={(e) => e.preventDefault()}
                                                onClick={submitAiBubbleSave}
                                            >
                                                Save
                                            </PrimaryButton>
                                        </div>
                                    </>
                                ) : (
                                    <>
                                        <div className="rt-blocks rt-blocks--ai-bubble">
                                            {displayBlocks.map(renderAiBlock)}
                                        </div>
                                        {loading && isLatest ? (
                                            <span className="rt-loading-caret">▌</span>
                                        ) : null}
                                    </>
                                )}
                            </div>
                            {messageEdit?.canEditAi && !aiBubbleEditOpen ? (
                                <div className="et-msg-pencil et-msg-pencil--ai">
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
                                </div>
                            ) : null}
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
                        <strong>{userCharName}:</strong> <ProseColored text={userInput} />
                    </div>
                )}

                <div className="rt-blocks">
                    {displayBlocks.map((b, i) => {
                        if (b.kind === 'impact') {
                            return (
                                <div key={i} className="rt-impact rt-block rt-block--action">
                                    <ProseColored text={`**${b.text}**`} />
                                </div>
                            );
                        }
                        if (b.kind === 'system') {
                            return (
                                <div
                                    key={i}
                                    className={`rt-system rt-block rt-block--system${b.ruleBlock ? ' rt-system--rule-block' : ''}`}
                                >
                                    {b.text}
                                </div>
                            );
                        }
                        if (b.kind === 'dialogue') {
                            const ch = findCharacterByName(characters, b.speaker);
                            const ident = (
                                <div className="rt-dialogue-ident">
                                    <Portrait
                                        speaker={b.speaker}
                                        portraitMap={portraitMap}
                                        portraitUrlForSpeaker={portraitUrlForSpeaker}
                                    />
                                    <span className="rt-dialogue-speaker">{b.speaker}</span>
                                </div>
                            );
                            return (
                                <div key={i} className="rt-dialogue-row rt-block rt-block--speaking">
                                    {ch ? <CharacterHoverTip character={ch}>{ident}</CharacterHoverTip> : ident}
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
                                        <ProseColored text={thoughtBodyText(b.text)} />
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
                    {loading && isLatest && <span className="rt-loading-caret">▌</span>}
                </div>
            </div>
        </div>
    );
}
