import { forwardRef, useState } from 'react';

/**
 * Interactive item with light CSS scale on hover/press (no spring loop).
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

    const scale = disabled ? 1 : pressed ? 0.985 : hovered ? 1.008 : 1;

    return (
        <Tag
            ref={ref}
            type={Tag === 'button' ? type : undefined}
            tabIndex={disabled ? -1 : 0}
            role={Tag !== 'button' ? 'button' : undefined}
            disabled={disabled}
            className={className}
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
        </Tag>
    );
});

export default InteractiveItem;
