import { useEffect, useState } from 'react';
import { PLAY_NARROW_MQ, isPlayNarrow } from '../utils/playNarrow';

/**
 * Phone layout flag for components that must change structure, not just styling.
 * Mirrors `html.et-narrow` (see utils/playNarrow.js): width breakpoint plus the
 * forced-"Desktop site" case a media query alone cannot see.
 */
export function useNarrowLayout() {
    const [narrow, setNarrow] = useState(() => isPlayNarrow());

    useEffect(() => {
        const sync = () => setNarrow(isPlayNarrow());
        sync();
        const mq = window.matchMedia(PLAY_NARROW_MQ);
        mq.addEventListener('change', sync);
        window.addEventListener('resize', sync);
        window.addEventListener('orientationchange', sync);
        return () => {
            mq.removeEventListener('change', sync);
            window.removeEventListener('resize', sync);
            window.removeEventListener('orientationchange', sync);
        };
    }, []);

    return narrow;
}
