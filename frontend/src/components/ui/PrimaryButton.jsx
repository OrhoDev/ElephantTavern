import { forwardRef, useState } from 'react';

const PrimaryButton = forwardRef(function PrimaryButton(
    { children, className = '', disabled, type = 'button', onClick, style, ...rest },
    ref,
) {
    const [pressed, setPressed] = useState(false);
    const [hovered, setHovered] = useState(false);

    const scale = disabled ? 1 : pressed ? 0.985 : hovered ? 1.008 : 1;

    return (
        <button
            ref={ref}
            type={type}
            disabled={disabled}
            className={`et-btn et-btn--primary et-type-btn ${className}`.trim()}
            style={{
                ...style,
                transform: `scale(${scale})`,
                transition: 'transform 0.12s ease',
            }}
            onMouseDown={() => !disabled && setPressed(true)}
            onMouseUp={() => setPressed(false)}
            onMouseEnter={() => !disabled && setHovered(true)}
            onMouseLeave={() => {
                setPressed(false);
                setHovered(false);
            }}
            onTouchStart={() => !disabled && setPressed(true)}
            onTouchEnd={() => setPressed(false)}
            onClick={disabled ? undefined : onClick}
            {...rest}
        >
            {children}
        </button>
    );
});

export default PrimaryButton;
