import { useEffect } from 'react';

/**
 * Keep the play shell inside the visual viewport when the software keyboard opens.
 * Writes --vv-height and --kb-inset on :root.
 */
export function useVisualViewportInsets() {
    useEffect(() => {
        if (typeof window === 'undefined') return undefined;
        const root = document.documentElement;
        const sync = () => {
            const vv = window.visualViewport;
            const layoutH = window.innerHeight || 0;
            if (!vv) {
                root.style.setProperty('--vv-height', `${layoutH}px`);
                root.style.setProperty('--kb-inset', '0px');
                root.classList.remove('et-kb-open');
                return;
            }
            const height = Math.round(vv.height);
            const inset = Math.max(0, Math.round(layoutH - vv.height - vv.offsetTop));
            const layoutDelta = Math.max(0, layoutH - height);
            root.style.setProperty('--vv-height', `${height}px`);
            root.style.setProperty('--kb-inset', `${inset}px`);
            // Hide the tab bar when the keyboard is open (classic inset or Android resize-content).
            const keyboardOpen = inset > 80 || layoutDelta > 140;
            root.classList.toggle('et-kb-open', keyboardOpen);
        };
        sync();
        const vv = window.visualViewport;
        window.addEventListener('resize', sync);
        vv?.addEventListener('resize', sync);
        vv?.addEventListener('scroll', sync);
        return () => {
            window.removeEventListener('resize', sync);
            vv?.removeEventListener('resize', sync);
            vv?.removeEventListener('scroll', sync);
            root.classList.remove('et-kb-open');
        };
    }, []);
}
