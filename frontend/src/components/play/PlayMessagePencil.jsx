import './playMessagePencil.css';
import { useCallback, useEffect, useMemo, useState } from 'react';
import GhostButton from '../ui/GhostButton';
import PrimaryButton from '../ui/PrimaryButton';
import { Icons } from '../ui/Icons';
import { aiBlocksFromTurn, blocksToEditablePlain, plainToPanels } from '../../utils/turnEditing';

/** Sync textarea draft to ref when user editor is open (draft-bar regenerate uses override). */
export function useSyncUserOverrideRef(ref, editOpen, draftText, canonicalUser) {
    useEffect(() => {
        const r = ref;
        if (!r) return;
        if (!editOpen) {
            r.current = null;
            return;
        }
        const base = String(canonicalUser ?? '').trim();
        const cur = String(draftText ?? '').trim();
        r.current = cur !== base ? String(draftText ?? '') : null;
    }, [ref, editOpen, draftText, canonicalUser]);
}

/**
 * Inline pencil + expandable editor anchored under the user or AI message (latest turn only from parent).
 * @param {'user' | 'ai'} props.role
 */
export default function PlayMessagePencil({
    role,
    enabled,
    busy,
    turn,
    canonUserInput = '',
    userOverrideRef,
    onRegenerateUser,
    onPatchAiPanels,
}) {
    const [open, setOpen] = useState(false);
    const [userDraft, setUserDraft] = useState('');
    const [aiDraft, setAiDraft] = useState('');

    const aiBlocks = useMemo(() => (turn ? aiBlocksFromTurn(turn) : []), [turn]);
    const aiPlain = useMemo(() => blocksToEditablePlain(aiBlocks), [aiBlocks]);

    useEffect(() => {
        if (role === 'user' && open) setUserDraft(canonUserInput);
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
        if (!trimmed) return;
        await onRegenerateUser?.({ user_input: trimmed });
        close();
    }, [userDraft, onRegenerateUser, close]);

    const handleAiSave = useCallback(async () => {
        const panels = plainToPanels(aiDraft);
        if (!panels.length) return;
        await onPatchAiPanels?.({ panels });
        close();
    }, [aiDraft, onPatchAiPanels, close]);

    if (!enabled || !turn) return null;

    const disabled = !!busy;

    return (
        <div className={`et-msg-pencil et-msg-pencil--${role}`}>
            {!open ? (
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
            ) : (
                <div className="et-msg-pencil__popover">
                    {role === 'user' ? (
                        <textarea
                            className="et-msg-pencil__textarea"
                            value={userDraft}
                            onChange={(e) => setUserDraft(e.target.value)}
                            rows={Math.min(8, Math.max(3, 1 + String(userDraft).split('\n').length))}
                            spellCheck
                            disabled={disabled}
                            aria-label="Edited user message"
                        />
                    ) : (
                        <>
                            <p className="et-msg-pencil__hint">
                                Paragraphs → narration; <code>Name: &quot;…&quot;</code> → dialogue.
                            </p>
                            <textarea
                                className="et-msg-pencil__textarea et-msg-pencil__textarea--tall"
                                value={aiDraft}
                                onChange={(e) => setAiDraft(e.target.value)}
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
                                className="et-draft-regen"
                                disabled={disabled || !String(userDraft).trim()}
                                title="Regenerate with edited message"
                                onClick={handleUserRegen}
                            >
                                <Icons.RegenerateLoop className="et-draft-icon" aria-hidden />
                            </GhostButton>
                        ) : (
                            <PrimaryButton
                                type="button"
                                disabled={disabled}
                                onClick={handleAiSave}
                                title="Save edited reply"
                                className="et-msg-pencil__save"
                            >
                                Save
                            </PrimaryButton>
                        )}
                    </div>
                </div>
            )}
        </div>
    );
}
