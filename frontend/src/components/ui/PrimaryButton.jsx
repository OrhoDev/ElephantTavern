import { forwardRef, useState } from 'react';
import { useSpring, animated } from '@react-spring/web';
import { SPRING_PRESS } from '../../springs';

const PrimaryButton = forwardRef(function PrimaryButton(
    { children, className = '', disabled, type = 'button', onClick, style, ...rest },
    ref,
) {
    const [pressed, setPressed] = useState(false);
    const [hovered, setHovered] = useState(false);

    const springs = useSpring({
        transform: disabled
            ? 'scale(1)'
            : pressed
            ? 'scale(0.985)'
            : hovered
            ? 'scale(1.008)'
            : 'scale(1)',
        boxShadow: hovered && !disabled
            ? '0 0 15px hsla(var(--hue-accent), var(--sat-accent), var(--lit-accent), 0.4), inset 0 1px 0 rgba(255,255,255,0.2)'
            : '0 0 0px hsla(var(--hue-accent), var(--sat-accent), var(--lit-accent), 0), inset 0 1px 0 rgba(255,255,255,0.1)',
        config: SPRING_PRESS,
    });

    return (
        <animated.button
            ref={ref}
            type={type}
            disabled={disabled}
            className={`et-btn et-btn--primary et-type-btn ${className}`.trim()}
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

export default PrimaryButton;
