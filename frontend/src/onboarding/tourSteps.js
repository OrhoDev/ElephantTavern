/** Product / contextual tours. */

export const TOUR_LS_KEY = 'et_product_tour_v3';

export function isTourDone() {
    try {
        return localStorage.getItem(TOUR_LS_KEY) === 'done';
    } catch {
        return true;
    }
}

export function markTourDone() {
    try {
        localStorage.setItem(TOUR_LS_KEY, 'done');
    } catch {
        /* ignore */
    }
}

export function clearTourDone() {
    try {
        localStorage.removeItem(TOUR_LS_KEY);
    } catch {
        /* ignore */
    }
}

/**
 * @typedef {{
 *   id: string,
 *   title: string,
 *   body: string,
 *   target?: string,
 *   view?: 'HOME'|'STUDIO'|'SETTINGS'|'CHAT',
 *   placement?: 'bottom'|'top'|'left'|'right'|'auto',
 *   fullTarget?: boolean,
 * }} TourStep
 */

/** @type {TourStep[]} */
export const TOUR_STEPS = [
    {
        id: 'welcome',
        title: 'Welcome to ElephantTavern',
        body: 'A short walk through Home, Studio, and Settings. Click the dimmed area or press Next to continue. Skip anytime. Later, the ? in the top-right opens a guide for the screen you are on.',
        view: 'HOME',
        placement: 'bottom',
    },
    {
        id: 'nav-home',
        title: 'Home',
        body: 'Worlds, characters, and recent chats live here. Start play from a card on the shelves below.',
        target: 'nav-home',
        view: 'HOME',
        placement: 'bottom',
    },
    {
        id: 'home-worlds',
        title: 'Worlds',
        body: 'World packs with lore and cast. Ashfall Crossing is included as a demo you can open right away. New world opens Studio.',
        target: 'home-worlds',
        view: 'HOME',
        placement: 'auto',
    },
    {
        id: 'home-characters',
        title: 'Characters',
        body: 'People you can chat with or edit. Create, import, and browse use the same paths as Studio and Forge.',
        target: 'home-characters',
        view: 'HOME',
        placement: 'auto',
    },
    {
        id: 'nav-forge',
        title: 'Forge (+)',
        body: 'Quick create for a world, character, persona, technique, item, or track. Opens Studio ready to fill in the new entry.',
        target: 'nav-forge',
        view: 'HOME',
        placement: 'bottom',
    },
    {
        id: 'nav-studio',
        title: 'Studio',
        body: 'Where you author content on disk. It reopens your last edit. Use ? while in Studio for a longer walkthrough.',
        target: 'nav-studio',
        view: 'HOME',
        placement: 'bottom',
    },
    {
        id: 'nav-settings',
        title: 'Settings',
        body: 'API keys and model routing. Chat needs a provider key or a running Ollama instance.',
        target: 'nav-settings',
        view: 'SETTINGS',
        placement: 'bottom',
    },
    {
        id: 'settings-keys',
        title: 'API keys',
        body: 'Add a key and test the row. Free-tier routing is under Model assignments. Use ? here for the Models guide.',
        target: 'settings-keys',
        view: 'SETTINGS',
        placement: 'auto',
    },
    {
        id: 'nav-chat',
        title: 'Chat',
        body: 'Your active session. Stays disabled until you start or resume from Home. Font, BGM, and god mode are in Chat drawers.',
        target: 'nav-chat',
        view: 'HOME',
        placement: 'bottom',
    },
    {
        id: 'finish',
        title: 'You are set',
        body: 'Open Ashfall or any character card to play. The ? control stays in the top-right on Home, Studio, and Settings when you want a guide again.',
        view: 'HOME',
        placement: 'bottom',
    },
];

/** @type {TourStep[]} */
export const STUDIO_GUIDE_STEPS = [
    {
        id: 'studio-welcome',
        title: 'Studio guide',
        body: 'Edits save as JSON in your data folder. Play loads that same catalog. Click the dimmed area or Next to continue.',
        view: 'STUDIO',
        placement: 'bottom',
    },
    {
        id: 'studio-sidebar',
        title: 'Catalog',
        body: 'Browse and select characters, worlds, techniques, items, and tracks. Ashfall Crossing is seeded as a full example.',
        target: 'studio-sidebar',
        view: 'STUDIO',
        placement: 'right',
        fullTarget: true,
    },
    {
        id: 'studio-actions',
        title: 'Create',
        body: 'These chips start a new entry. Personas are player identities; characters are cast tied to a world.',
        target: 'studio-actions',
        view: 'STUDIO',
        placement: 'right',
    },
    {
        id: 'studio-main',
        title: 'Editor',
        body: 'The selected entry opens here. Save writes to disk. Unsaved changes ask before you switch away.',
        target: 'studio-main',
        view: 'STUDIO',
        placement: 'left',
        fullTarget: true,
    },
    {
        id: 'studio-done',
        title: 'Done',
        body: 'Studio restores your last edit next time. Open ? in the top-right whenever you want this guide again.',
        view: 'STUDIO',
        placement: 'bottom',
    },
];

/** @type {TourStep[]} */
export const MODELS_GUIDE_STEPS = [
    {
        id: 'models-welcome',
        title: 'Models guide',
        body: 'Keys unlock providers. Assignments choose which model runs each task. Budget limits how much history fits in a turn.',
        view: 'SETTINGS',
        placement: 'bottom',
    },
    {
        id: 'models-keys',
        title: 'API keys',
        body: 'Add Groq, OpenAI, Anthropic, Gemini, or point at local Ollama. Test a row after saving. Chat will not run without a key or Ollama.',
        target: 'settings-keys',
        view: 'SETTINGS',
        placement: 'auto',
    },
    {
        id: 'models-assign',
        title: 'Model assignments',
        body: 'Narrator writes prose. Intent reads the player. Other tasks handle rules and memory. Primary and fallbacks cover outages. Apply free-tier preset fills a cheap chain.',
        target: 'settings-assign',
        view: 'SETTINGS',
        placement: 'auto',
    },
    {
        id: 'models-usage',
        title: 'Usage and budget',
        body: 'Rough cost per turn and how much memory stays in the prompt. Raise the budget for longer scenes; lower it to save tokens.',
        target: 'settings-usage',
        view: 'SETTINGS',
        placement: 'auto',
    },
    {
        id: 'models-done',
        title: 'Done',
        body: 'Play prefs such as font and Smart BGM live in Chat drawers. Open ? on Settings to run this guide again.',
        view: 'SETTINGS',
        placement: 'bottom',
    },
];
