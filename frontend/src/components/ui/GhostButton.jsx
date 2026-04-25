import { forwardRef, useState } from 'react';
import { useSpring, animated } from '@react-spring/web';
import { SPRING_SNAPPY } from '../../springs';

const GhostButton = forwardRef(function GhostButton(
    { children, className = '', disabled, type = 'button', onClick, style, ...rest },
    ref,
) {
    const [pressed, setPressed] = useState(false);
    const [hovered, setHovered] = useState(false);

    const springs = useSpring({
        transform: disabled ? 'scale(1)' : pressed ? 'scale(0.98)' : hovered ? 'scale(1.02)' : 'scale(1)',
        opacity: disabled ? 0.5 : hovered ? 1 : 0.8,
        config: SPRING_SNAPPY,
    });

    return (
        <animated.button
            ref={ref}
            type={type}
            disabled={disabled}
            className={`et-btn et-btn--ghost et-type-btn ${className}`.trim()}
            style={{ ...style, ...springs }}
            onMouseDown={() => !disabled && setPressed(true)}
            onMouseUp={() => setPressed(false)}
            onMouseEnter={() => !disabled && setHovered(true)}
            onMouseLeave={() => { setPressed(false); setHovered(false); }}
            onTouchStart={() => !disabled && setPressed(true)}
            onTouchEnd={() => setPressed(false)}
            onClick={disabled ? undefined : onClick}
            {...rest}
        >
            {children}
        </animated.button>
    );
});

export default GhostButton;
