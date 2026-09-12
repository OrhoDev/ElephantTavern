import { forwardRef } from 'react';

const PrimaryButton = forwardRef(function PrimaryButton(
    { children, className = '', disabled, type = 'button', onClick, style, ...rest },
    ref,
) {
    return (
        <button
            ref={ref}
            type={type}
            disabled={disabled}
            className={`et-btn et-btn--primary et-type-btn ${className}`.trim()}
            style={style}
            onClick={disabled ? undefined : onClick}
            {...rest}
        >
            {children}
        </button>
    );
});

export default PrimaryButton;
