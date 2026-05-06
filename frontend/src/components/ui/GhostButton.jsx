import { forwardRef } from 'react';

const GhostButton = forwardRef(function GhostButton(
    { children, className = '', disabled, type = 'button', onClick, style, ...rest },
    ref,
) {
    return (
        <button
            ref={ref}
            type={type}
            disabled={disabled}
            className={`et-btn et-btn--ghost et-type-btn ${className}`.trim()}
            style={{ ...style, opacity: disabled ? 0.5 : 1 }}
            onClick={disabled ? undefined : onClick}
            {...rest}
        >
            {children}
        </button>
    );
});

export default GhostButton;
