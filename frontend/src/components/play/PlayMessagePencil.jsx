import './playMessagePencil.css';
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import GhostButton from '../ui/GhostButton';
import PinMessageButton from './PinMessageButton';
import StyleFeedbackButtons from './StyleFeedbackButtons';
import PrimaryButton from '../ui/PrimaryButton';
import { Icons } from '../ui/Icons';
import { applyAutoPairKeyDown } from '../../utils/autoPairMarkers';
import { aiBlocksFromTurn, blocksToEditablePlain } from '../../utils/turnEditing';
import { isImeComposing } from '../../utils/imeEvent';
import { usePlayPreferences } from '../../context/PlayPreferencesProvider';

export function useSyncUserOverrideRef(overrideRef, editOpen, draftText, canonicalUser) {
    useEffect(() => {
        if (!overrideRef) return;
        if (!editOpen) {
            overrideRef.current = null;
            return;
        }
        const base = String(canonicalUser ?? '').trim();
        const cur = String(draftText ?? '').trim();
        overrideRef.current = cur !== base ? String(draftText ?? '') : null;
    }, [overrideRef, editOpen, draftText, canonicalUser]);
}

export default function PlayMessagePencil({
    role,
    enabled,
    busy,
    turn,
    canonUserInput = '',
    userOverrideRef,
    onRegenerateUser,
    onPatchAiPanels,
    turnNumber = null,
    pinnedMessages = [],
    onTogglePin = null,
    styleFeedbackByTurn = {},
    onRateNarration = null,
}) {
    const { proseMarkers } = usePlayPreferences();
    const [open, setOpen] = useState(false);
    const [copied, setCopied] = useState(false);
    const [userDraft, setUserDraft] = useState('');
    const [aiDraft, setAiDraft] = useState('');
    const failedEditRef = useRef('');

    const aiBlocks = useMemo(() => (turn ? aiBlocksFromTurn(turn) : []), [turn]);
    const aiPlain = useMemo(() => blocksToEditablePlain(aiBlocks), [aiBlocks]);

    useEffect(() => {
        if (role === 'user' && open) {
            setUserDraft(failedEditRef.current || canonUserInput);
            failedEditRef.current = '';
        }
    }, [role, open, canonUserInput]);

    useEffect(() => {
        if (role === 'ai' && open) setAiDraft(aiPlain);
    }, [role, open, aiPlain]);

    useSyncUserOverrideRef(userOverrideRef, role === 'user' && open, userDraft, canonUserInput);

    const close = useCallback(() => {
        setOpen(false);
        if (role === 'user') setUserDraft('');
        else setAiDraft('');
    }, [role]);

    const handleUserRegen = useCallback(async () => {
        const trimmed = String(userDraft ?? '').trim();
        if (!trimmed || busy) return;
        close();
        // The reply failed: hand the edited wording back instead of dropping it.
        if (await onRegenerateUser?.({ user_input: trimmed }) === false) {
            failedEditRef.current = trimmed;
            setOpen(true);
        }
    }, [userDraft, onRegenerateUser, close, busy]);

    const handleAiSave = useCallback(async () => {
        const plain = String(aiDraft ?? '').trim();
        if (!plain || busy) return;
        const ok = await onPatchAiPanels?.({ narration_text: plain });
        if (ok) close();
    }, [aiDraft, onPatchAiPanels, close, busy]);

    const onEditKeyDown = useCallback((e) => {
        if (isImeComposing(e)) return;
        const paired = applyAutoPairKeyDown(e, {
            markers: proseMarkers,
            setValue: role === 'user' ? setUserDraft : setAiDraft,
        });
        if (paired) return;
        if (e.key !== 'Enter' || e.shiftKey) return;
        e.preventDefault();
        if (role === 'user') void handleUserRegen();
        else void handleAiSave();
    }, [role, handleUserRegen, handleAiSave, proseMarkers]);

    const copyText = role === 'user' ? canonUserInput : aiPlain;

    const copyMessage = useCallback(async () => {
        const text = String(copyText ?? '').trim();
        if (!text || busy) return;
        try {
            await navigator.clipboard.writeText(text);
            setCopied(true);
            window.setTimeout(() => setCopied(false), 1200);
        } catch {
            setCopied(false);
        }
    }, [copyText, busy]);

    if (!enabled || !turn) return null;

    const disabled = !!busy;

    return (
        <div className={`et-msg-pencil et-msg-pencil--${role}`}>
            {!open ? (
                <div className="et-msg-pencil__actions">
                    <PinMessageButton
                        turn={turnNumber ?? turn?.turn ?? turn?.turn_count}
                        role={role === 'user' ? 'user' : 'narrator'}
                        text={copyText}
                        pins={pinnedMessages}
                        busy={disabled}
                        onToggle={onTogglePin}
                    />
                    {role === 'ai' ? (
                        <StyleFeedbackButtons
                            turn={turnNumber ?? turn?.turn ?? turn?.turn_count}
                            hasNarration={Boolean(String(copyText ?? '').trim())}
                            busy={disabled}
                            sentiment={
                                styleFeedbackByTurn?.[
                                    Number(turnNumber ?? turn?.turn ?? turn?.turn_count)
                                ] || null
                            }
                            onRate={onRateNarration}
                        />
                    ) : null}
                    <GhostButton
                        type="button"
                        className="et-msg-pencil__btn et-draft-btn et-draft-btn--icon"
                        disabled={disabled || !String(copyText ?? '').trim()}
                        onMouseDown={(e) => e.preventDefault()}
                        onClick={copyMessage}
                        title={copied ? 'Copied' : (role === 'user' ? 'Copy your message' : 'Copy reply')}
                        aria-label={copied ? 'Copied' : (role === 'user' ? 'Copy your message' : 'Copy reply')}
                    >
                        <Icons.Copy className="et-draft-icon" aria-hidden />
                    </GhostButton>
                    <GhostButton
                        type="button"
                        className="et-msg-pencil__btn et-draft-btn et-draft-btn--icon"
                        disabled={disabled}
                        onMouseDown={(e) => e.preventDefault()}
                        onClick={() => setOpen(true)}
                        title={role === 'user' ? 'Edit your message, then regenerate' : 'Edit assistant reply'}
                        aria-label={role === 'user' ? 'Edit your message' : 'Edit assistant reply'}
                    >
                        <Icons.Edit className="et-draft-icon" aria-hidden />
                    </GhostButton>
                </div>
            ) : (
                <div className="et-msg-pencil__popover">
                    {role === 'user' ? (
                        <textarea
                            className="et-msg-pencil__textarea"
                            value={userDraft}
                            onChange={(e) => setUserDraft(e.target.value)}
                            onKeyDown={onEditKeyDown}
                            rows={Math.min(8, Math.max(3, 1 + String(userDraft).split('\n').length))}
                            spellCheck
                            disabled={disabled}
                            aria-label="Edited user message"
                        />
                    ) : (
                        <>
                            <textarea
                                className="et-msg-pencil__textarea et-msg-pencil__textarea--tall"
                                value={aiDraft}
                                onChange={(e) => setAiDraft(e.target.value)}
                                onKeyDown={onEditKeyDown}
                                rows={6}
                                spellCheck
                                disabled={disabled}
                                aria-label="Edited assistant reply"
                            />
                        </>
                    )}
                    <div className="et-msg-pencil__row">
                        <GhostButton type="button" disabled={disabled} onClick={close} title="Cancel">
                            <Icons.X className="et-draft-icon" aria-hidden />
                        </GhostButton>
                        {role === 'user' ? (
                            <GhostButton
                                type="button"
                                className="et-draft-confirm"
                                disabled={disabled || !String(userDraft).trim()}
                                title="Confirm edited message"
                                aria-label="Confirm edited message"
                                onClick={handleUserRegen}
                            >
                                <Icons.Check className="et-draft-icon" aria-hidden />
                            </GhostButton>
                        ) : (
                            <PrimaryButton
                                type="button"
                                disabled={disabled}
                                onClick={handleAiSave}
                                title="Save edited reply"
                                aria-label="Save edited reply"
                                className="et-msg-pencil__save"
                            >
                                <Icons.Check className="et-draft-icon" aria-hidden />
                            </PrimaryButton>
                        )}
                    </div>
                </div>
            )}
        </div>
    );
}
