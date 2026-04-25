import { forwardRef, useState } from 'react';
import { useSpring, animated } from '@react-spring/web';
import { SPRING_PRESS } from '../../springs';

/**
 * A generic interactive item (button variant) that applies the full
 * global interaction system:
 *   - Hover  → highlight + scale(1.02) spring
 *   - Active → same, persistent via .active class
 *              Also gets a thin gray border via box-shadow
 *   - Press  → scale(0.96) spring
 *
 * Use instead of plain <button> wherever the interaction system applies
 * (list items, nav items, cards, etc.).
 */
const InteractiveItem = forwardRef(function InteractiveItem(
    {
        children,
        className = '',
        disabled,
        type = 'button',
        onClick,
        style,
        as: Tag = 'button',
        ...rest
    },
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
        config: SPRING_PRESS,
    });

    const AnimatedTag = animated[Tag] ?? animated.button;

    return (
        <AnimatedTag
            ref={ref}
            type={Tag === 'button' ? type : undefined}
            tabIndex={disabled ? -1 : 0}
            role={Tag !== 'button' ? 'button' : undefined}
            disabled={disabled}
            className={className}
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
        </AnimatedTag>
    );
});

export default InteractiveItem;
