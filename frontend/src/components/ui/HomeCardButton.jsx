import { useState } from 'react';
import { useSpring, animated } from '@react-spring/web';
import { SPRING_SNAPPY } from '../../springs';

/** Home portrait / world cards: hover lift + press scale (layout unchanged). */
export default function HomeCardButton({ className = '', disabled, onClick, children, ...rest }) {
    const [hover, setHover] = useState(false);
    const [pressed, setPressed] = useState(false);
    const springs = useSpring({
        transform: `scale(${pressed && !disabled ? 0.985 : hover && !disabled ? 1.02 : 1})`,
        config: SPRING_SNAPPY,
    });

    return (
        <animated.button
            type="button"
            className={className}
            disabled={disabled}
            style={springs}
            onMouseEnter={() => setHover(true)}
            onMouseLeave={() => {
                setHover(false);
                setPressed(false);
            }}
            onMouseDown={() => !disabled && setPressed(true)}
            onMouseUp={() => setPressed(false)}
            onTouchStart={() => !disabled && setPressed(true)}
            onTouchEnd={() => setPressed(false)}
            onClick={disabled ? undefined : onClick}
            {...rest}
        >
            {children}
        </animated.button>
    );
}
