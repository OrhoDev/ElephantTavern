/** Preserve scroll position when turn content height changes (regen clearing prose). */

export const PLAY_SCROLL_NEAR_BOTTOM_PX = 120;

export function getPlayScrollHost() {
    return document.querySelector('.play-main-column .scroll-host');
}

export function maxScrollTop(el) {
    if (!el) return 0;
    return Math.max(0, el.scrollHeight - el.clientHeight);
}

export function isScrollNearBottom(el, threshold = PLAY_SCROLL_NEAR_BOTTOM_PX) {
    if (!el) return false;
    return maxScrollTop(el) - el.scrollTop <= threshold;
}

/** Pin the play transcript to the bottom (correct max, not scrollHeight alone). */
export function stickScrollToBottom(el) {
    if (!el) return;
    el.scrollTop = maxScrollTop(el);
}

export function captureScrollAnchor() {
    const el = getPlayScrollHost();
    if (!el) return null;
    return {
        el,
        scrollTop: el.scrollTop,
        scrollHeight: el.scrollHeight,
    };
}

export function restoreScrollAnchor(snapshot) {
    if (!snapshot?.el) return;
    const { el, scrollTop, scrollHeight } = snapshot;
    const apply = () => {
        const delta = el.scrollHeight - scrollHeight;
        el.scrollTop = Math.max(0, scrollTop + delta);
    };
    requestAnimationFrame(() => {
        apply();
        requestAnimationFrame(() => {
            apply();
            setTimeout(apply, 60);
        });
    });
}

/**
 * While `shouldStick` returns true, keep the scroll host pinned when its content grows.
 * Returns a cleanup function.
 */
export function observePlayScrollStick(el, shouldStick) {
    if (!el || typeof shouldStick !== 'function') return () => {};
    let raf = 0;
    const onResize = () => {
        if (!shouldStick()) return;
        cancelAnimationFrame(raf);
        raf = requestAnimationFrame(() => {
            if (shouldStick()) stickScrollToBottom(el);
        });
    };
    const ro = new ResizeObserver(onResize);
    ro.observe(el);
    const inner = el.firstElementChild;
    if (inner && inner !== el) ro.observe(inner);
    return () => {
        ro.disconnect();
        cancelAnimationFrame(raf);
    };
}
