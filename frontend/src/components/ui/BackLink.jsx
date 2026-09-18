import GhostButton from './GhostButton';
import { Icons } from './Icons';

/** Shared back control for drawers, Studio phone, and similar surfaces. */
export default function BackLink({
    children,
    onClick,
    className = '',
    type = 'button',
    ...rest
}) {
    return (
        <GhostButton
            type={type}
            className={`et-back-link ${className}`.trim()}
            onClick={onClick}
            {...rest}
        >
            <Icons.ChevronLeft className="et-back-link__icon" aria-hidden />
            <span className="et-back-link__label">{children}</span>
        </GhostButton>
    );
}
