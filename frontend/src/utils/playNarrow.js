/** Shared breakpoint for full-engine phone layout (same SPA as desktop). */
export const PLAY_NARROW_MQ = '(max-width: 900px)';
export const PLAY_NARROW_PX = 900;

/** Touch-primary device (phone / tablet). A touchscreen laptop reports hover: hover. */
function isTouchPrimary() {
    if (typeof window === 'undefined') return false;
    return window.matchMedia('(hover: none) and (pointer: coarse)').matches;
}

function physicalShortSide() {
    if (typeof window === 'undefined' || !window.screen) return 0;
    const w = Number(window.screen.width) || 0;
    const h = Number(window.screen.height) || 0;
    if (!w || !h) return w || h;
    return Math.min(w, h);
}

/**
 * True when a touch device is being served an inflated desktop viewport
 * ("Desktop site" / "Request Desktop Website"): the CSS viewport reports ~980px
 * while the screen is still phone-sized, so `max-width` alone keeps the desktop
 * shell squeezed onto the phone.
 */
function isForcedDesktopViewport() {
    if (!isTouchPrimary()) return false;
    const short = physicalShortSide();
    if (!(short > 0 && short <= PLAY_NARROW_PX)) return false;
    return window.innerWidth > short + 40;
}

export function isPlayNarrow() {
    if (typeof window === 'undefined') return false;
    if (window.matchMedia(PLAY_NARROW_MQ).matches) return true;
    return isForcedDesktopViewport();
}

/** Pull an inflated desktop viewport back to the real device width. */
function restoreDeviceViewport() {
    if (typeof document === 'undefined') return;
    const meta = document.querySelector('meta[name="viewport"]');
    if (!meta || meta.dataset.etNarrowViewport === '1') return;
    if (!isForcedDesktopViewport()) return;
    meta.dataset.etNarrowViewport = '1';
    meta.setAttribute(
        'content',
        `width=${Math.round(physicalShortSide())}, initial-scale=1.0, viewport-fit=cover, interactive-widget=resizes-content`,
    );
}

function applyNarrowClass() {
    if (typeof document === 'undefined') return false;
    restoreDeviceViewport();
    const on = isPlayNarrow();
    document.documentElement.classList.toggle('et-narrow', on);
    return on;
}

/**
 * Keep `html.et-narrow` in sync. Call once at boot, before React renders:
 * phone CSS is scoped to that class so it outranks component stylesheets that
 * load later in the cascade.
 */
export function installPlayNarrowClass() {
    if (typeof window === 'undefined') return () => {};
    applyNarrowClass();
    const mq = window.matchMedia(PLAY_NARROW_MQ);
    const onChange = () => applyNarrowClass();
    mq.addEventListener('change', onChange);
    window.addEventListener('resize', onChange);
    window.addEventListener('orientationchange', onChange);
    return () => {
        mq.removeEventListener('change', onChange);
        window.removeEventListener('resize', onChange);
        window.removeEventListener('orientationchange', onChange);
    };
}
