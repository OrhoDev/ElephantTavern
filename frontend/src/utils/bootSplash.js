/** Show or hide the static boot splash in index.html (outside #root). */
export function settleWithTimeout(promise, ms, label = 'timeout') {
    return new Promise((resolve, reject) => {
        const t = window.setTimeout(() => reject(new Error(label)), ms);
        promise.then(
            (value) => {
                window.clearTimeout(t);
                resolve(value);
            },
            (err) => {
                window.clearTimeout(t);
                reject(err);
            },
        );
    });
}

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
