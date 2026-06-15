/** @deprecated Use studioToolbarButton.js — kept for Vite HMR / stale import compatibility. */
export { STUDIO_TOOLBAR_BTN_CLASS } from './studioToolbarButton';
export { STUDIO_TOOLBAR_BTN_CLASS as STUDIO_JSON_TOGGLE_CLASS } from './studioToolbarButton';

import { STUDIO_TOOLBAR_BTN_CLASS } from './studioToolbarButton';

export function studioJsonToggleClass() {
    return STUDIO_TOOLBAR_BTN_CLASS;
}
