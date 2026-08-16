/** Shared breakpoint for full-engine phone layout (Silly-style same SPA). */
export const PLAY_NARROW_MQ = '(max-width: 900px)';

export function isPlayNarrow() {
    return typeof window !== 'undefined' && window.matchMedia(PLAY_NARROW_MQ).matches;
}
