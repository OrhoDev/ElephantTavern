import GhostButton from './GhostButton';
import { Icons } from './Icons';

/**
 * Shared panel/dialog dismiss control — borderless X, same look site-wide.
 * Do not combine with et-icon-action (that class adds a chrome box).
 */
export default function ModalCloseButton({
    className = '',
    label = 'Close',
    title,
    'aria-label': ariaLabel,
    children,
    ...rest
}) {
    return (
        <GhostButton
            type="button"
            className={`et-modal-close ${className}`.trim()}
            title={title || label}
            aria-label={ariaLabel || label}
            {...rest}
        >
            {children ?? <Icons.X aria-hidden />}
        </GhostButton>
    );
}
