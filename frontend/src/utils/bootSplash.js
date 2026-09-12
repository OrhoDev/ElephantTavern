/** Show or hide the static boot splash in index.html (outside #root). */
export function setBootSplashVisible(visible) {
    const el = document.getElementById('et-boot-splash');
    if (!el) return;
    if (visible) {
        el.hidden = false;
        el.setAttribute('aria-busy', 'true');
    } else {
        el.hidden = true;
        el.setAttribute('aria-busy', 'false');
    }
}
