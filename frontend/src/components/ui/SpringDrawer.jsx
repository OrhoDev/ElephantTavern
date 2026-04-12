import { useSpring, animated } from '@react-spring/web';
import { useEffect } from 'react';
import { SPRING_SNAPPY } from '../../springs';

export default function SpringDrawer({ side, open, className = '', children, ...rest }) {
    const closedX = side === 'left' ? -320 : 320;
    const [springs, api] = useSpring(() => ({
        x: open ? 0 : closedX,
        opacity: open ? 1 : 0,
        config: SPRING_SNAPPY,
    }));

    useEffect(() => {
        api.start({
            x: open ? 0 : closedX,
            opacity: open ? 1 : 0,
        });
    }, [open, closedX, api]);

    return (
        <animated.aside
            className={`${className} play-drawer-spring`.trim()}
            style={{
                transform: springs.x.to((v) => `translateX(${v}px)`),
                opacity: springs.opacity,
                pointerEvents: open ? 'auto' : 'none',
            }}
            {...rest}
        >
            {children}
        </animated.aside>
    );
}
