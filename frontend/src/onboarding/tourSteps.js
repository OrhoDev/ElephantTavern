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
 *   studioFocus?: 'character'|'world'|'techniques'|'items'|'tracks'|'characters'|'worlds',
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
        body: 'World packs with lore and cast. Ashfall Crossing is included as a playable world. New world opens Studio. First-time installs also seed a Crossing Gate chat under Recent.',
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

/**
 * Deep Studio walkthrough. studioFocus opens the right catalog entry before measuring.
 * Written guide: docs/CREATE_WORLD_GUIDE.md
 * @type {TourStep[]}
 */
export const STUDIO_GUIDE_STEPS = [
    {
        id: 'studio-welcome',
        title: 'Studio guide',
        body: 'Studio writes the same JSON Play loads. This walk covers the catalog, characters, worlds, and libraries. Skip anytime. A longer written guide is in docs/CREATE_WORLD_GUIDE.md.',
        view: 'STUDIO',
        placement: 'bottom',
    },
    {
        id: 'studio-sidebar',
        title: 'Catalog',
        body: 'Left column: Characters, Worlds, Techniques, Items, and Tracks. Pick a row to open it in the editor. Studio restores your last non-draft selection next time.',
        target: 'studio-sidebar',
        view: 'STUDIO',
        placement: 'right',
        fullTarget: true,
    },
    {
        id: 'studio-actions',
        title: 'Create',
        body: 'Cast chips make characters and personas. World & library chips start worlds, techniques, items, and tracks. Forge (+) in the navbar does the same from anywhere.',
        target: 'studio-actions',
        view: 'STUDIO',
        placement: 'right',
        fullTarget: true,
    },
    {
        id: 'studio-filters',
        title: 'Character filters',
        body: 'Search and filter by world. Personas are player identities; characters are cast. Scope All groups by world when you are not searching.',
        target: 'studio-char-filters',
        view: 'STUDIO',
        studioFocus: 'characters',
        placement: 'right',
        fullTarget: true,
    },
    {
        id: 'studio-editing-context',
        title: 'Editing context',
        body: 'Global Template edits the shared library card. A world name saves a local patch for that world only. Opening from a world can lock the context.',
        target: 'studio-editing-context',
        view: 'STUDIO',
        studioFocus: 'character',
        placement: 'left',
        fullTarget: true,
    },
    {
        id: 'studio-char-form',
        title: 'Character form',
        body: 'Identity, Appearance, Voice, Background, and Dialogue are collapsible panels. Use Generate with AI from a pasted seed to fill prose. Save writes the character JSON.',
        target: 'studio-char-panels',
        view: 'STUDIO',
        studioFocus: 'character',
        placement: 'left',
        fullTarget: true,
    },
    {
        id: 'studio-char-toolbar',
        title: 'Save and tools',
        body: 'Save, Lint, Form/JSON, Import, and Export live in the editor head. Unsaved changes ask before you switch entries.',
        target: 'studio-char-toolbar',
        view: 'STUDIO',
        studioFocus: 'character',
        placement: 'left',
        fullTarget: true,
    },
    {
        id: 'studio-world-toolbar',
        title: 'World toolbar',
        body: 'Save World writes config, lore, and links. Lint checks cast and allow-lists. Incomplete worlds warn on save but still save if you confirm. Export packs a .etw; Import loads one.',
        target: 'studio-world-toolbar',
        view: 'STUDIO',
        studioFocus: 'world',
        placement: 'left',
        fullTarget: true,
    },
    {
        id: 'studio-world-seed',
        title: 'World prose and cast',
        body: 'Left column: paste a premise and Generate with AI, link library characters into cast, then attach techniques, items, and tracks when Mechanics is on.',
        target: 'studio-world-seed',
        view: 'STUDIO',
        studioFocus: 'world',
        placement: 'left',
        fullTarget: true,
    },
    {
        id: 'studio-world-layers',
        title: 'Lore and simulation',
        body: 'Right column: cover and name, Lore/Mechanics toggles, simulation voice, locations, scenarios, and lore sections. Section ids become keys in world.json.',
        target: 'studio-world-fields',
        view: 'STUDIO',
        studioFocus: 'world',
        placement: 'left',
        fullTarget: true,
    },
    {
        id: 'studio-libraries',
        title: 'Global libraries',
        body: 'Techniques, items, and tracks are shared assets. Create them here, then link them into worlds or grant them on characters. Play only sees what a world allows.',
        target: 'studio-nav-libraries',
        view: 'STUDIO',
        studioFocus: 'techniques',
        placement: 'right',
        fullTarget: true,
    },
    {
        id: 'studio-done',
        title: 'Done',
        body: 'Build order tip: world shell → lore → libraries → characters → link cast → lint → play from Home. Open ? anytime for this guide, or read docs/CREATE_WORLD_GUIDE.md for the full written version.',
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
