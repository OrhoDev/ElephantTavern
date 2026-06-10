import GhostButton from '../ui/GhostButton';
import { Icons } from '../ui/Icons';

export default function MessageBubbleActions({
    disabled = false,
    onCopy,
    onDelete,
    copyTitle = 'Copy message',
    deleteTitle = 'Delete turn',
}) {
    if (!onCopy && !onDelete) return null;

    return (
        <div className="et-msg-bubble-actions" role="group" aria-label="Message actions">
            {onCopy ? (
                <GhostButton
                    type="button"
                    className="et-draft-btn et-draft-btn--icon et-msg-bubble-actions__btn"
                    disabled={disabled}
                    title={copyTitle}
                    aria-label={copyTitle}
                    onClick={onCopy}
                >
                    <Icons.Copy className="et-draft-icon" aria-hidden />
                </GhostButton>
            ) : null}
            {onDelete ? (
                <GhostButton
                    type="button"
                    className="et-draft-btn et-draft-btn--icon et-msg-bubble-actions__btn"
                    disabled={disabled}
                    title={deleteTitle}
                    aria-label={deleteTitle}
                    onClick={onDelete}
                >
                    <Icons.Trash className="et-draft-icon" aria-hidden />
                </GhostButton>
            ) : null}
        </div>
    );
}
