/** Product / contextual tours. */

export const TOUR_LS_KEY = 'et_product_tour_v6';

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
 *   studioFocus?: 'character'|'world'|'techniques'|'items'|'tracks'|'status'|'characters'|'worlds',
 *   playFocus?: 'none'|'left'|'right'|'look',
 *   choiceWelcome?: boolean,
 * }} TourStep
 */

/**
 * Home Getting started (?). First-run keys live in SetupSheet; this tour is shelf
 * orientation only. Persistence key `et_product_tour_v6` is only for Setup Skip/Done.
 * @type {TourStep[]}
 */
export const HOME_GUIDE_STEPS = [
    {
        id: 'home-welcome',
        title: 'Home',
        body: 'This is where you pick a world, talk to someone, or reopen a chat. Crossing Gate and Ren\'s stall are ready on a fresh install whenever you are.',
        view: 'HOME',
        placement: 'bottom',
    },
    {
        id: 'home-worlds',
        title: 'Worlds',
        body: 'A world is a shared place with cast and lore. Open one to set who you play as, then Play.',
        target: 'home-worlds',
        view: 'HOME',
        placement: 'bottom',
        fullTarget: true,
    },
    {
        id: 'home-characters',
        title: 'Characters',
        body: 'People live here. Talk starts a one-character story with memory — same engine as a world, without extra cast walking in.',
        target: 'home-characters',
        view: 'HOME',
        placement: 'bottom',
        fullTarget: true,
    },
    {
        id: 'home-import',
        title: 'Start or bring in',
        body: 'The + in the top bar starts a new chat, or brings something in: a character card, a chat export (SillyTavern, Chub, Character.AI, Janitor, Backyard, or a Name: transcript), or a SillyTavern data folder on this PC.',
        target: 'nav-import',
        view: 'HOME',
        placement: 'bottom',
    },
    {
        id: 'home-done',
        title: 'That is Home',
        body: 'The question mark opens this guide again. Chat, Studio, and Settings each have their own.',
        view: 'HOME',
        placement: 'bottom',
    },
];

/** @deprecated Prefer HOME_GUIDE_STEPS; kept for older imports. */
export const TOUR_STEPS = HOME_GUIDE_STEPS;

export const CHAT_TOUR_LS_KEY = 'et_chat_tour_v2';

export function isChatTourDone() {
    try {
        return localStorage.getItem(CHAT_TOUR_LS_KEY) === 'done';
    } catch {
        return true;
    }
}

export function markChatTourDone() {
    try {
        localStorage.setItem(CHAT_TOUR_LS_KEY, 'done');
    } catch {
        /* ignore */
    }
}

export function clearChatTourDone() {
    try {
        localStorage.removeItem(CHAT_TOUR_LS_KEY);
    } catch {
        /* ignore */
    }
}

/**
 * Chat layout walkthrough (rails, stage, input). Auto once after setup; also from ?.
 * @type {TourStep[]}
 */
export const CHAT_GUIDE_STEPS = [
    {
        id: 'chat-welcome',
        title: 'How Chat is laid out',
        body: 'The story fills the screen. Tap Around to open a list: Cast, You, Look, Lore, Rules, God, Past, Sample, Logs, Find, and Help. You type your next line in the box at the bottom; Return adds a new line, Send submits.',
        view: 'CHAT',
        placement: 'bottom',
        playFocus: 'none',
    },
    {
        id: 'chat-around',
        title: 'Around',
        body: 'Cast shows who is in the scene. You is your sheet, time, and place. Look changes scene, weather, chapters, and narration length for this chat only. Lore is people and setting notes. Rules and God (Sandbox) are there too. Past, Sample, and Logs live in the same list.',
        target: 'play-around-trigger',
        view: 'CHAT',
        placement: 'bottom',
        playFocus: 'none',
    },
    {
        id: 'chat-left-drawer',
        title: 'Opening a panel',
        body: 'Pick a row and the sheet shows that panel. Use Back to return to the list, X or the dimmed area to close. On a phone the panel slides up from the bottom.',
        target: 'play-drawer-left',
        view: 'CHAT',
        placement: 'right',
        playFocus: 'left',
        fullTarget: true,
    },
    {
        id: 'chat-look',
        title: 'Look, this chat only',
        body: 'Look is for what takes effect as you change it: the scene line, time of day, weather, chapters, narration length, bar colors, layout, and sound. How you wrap action or speech — and the prose colors — live under Settings → Writing style, because they apply to every chat.',
        target: 'play-drawer-left',
        view: 'CHAT',
        placement: 'right',
        playFocus: 'look',
        fullTarget: true,
    },
    {
        id: 'chat-stage',
        title: 'Where the story appears',
        body: 'Narration and dialogue show up here as you play. Scroll up to reread earlier turns. When you have scrolled away from the latest line, a button appears so you can jump back down.',
        target: 'play-stage',
        view: 'CHAT',
        placement: 'left',
        playFocus: 'none',
        fullTarget: true,
    },
    {
        id: 'chat-right-rail',
        title: 'The right strip',
        body: 'You shows health and inventory when this world tracks them. Past lists other saved chats and turn history; Open timeline shows the fork tree so you can rewind or branch. Sample adjusts how wild or steady the writing feels. Logs opens after a turn if you want to see what the engine did behind the scenes.',
        target: 'play-rail-right',
        view: 'CHAT',
        placement: 'left',
        playFocus: 'none',
    },
    {
        id: 'chat-input',
        title: 'Your next line',
        body: 'Type what you want to say or do, then send. The wand next to send asks the model to fill a suggested line for you — it never sends on its own. Action, speech, and thought use the wrappers in Settings → Writing style (defaults: *action*, "speech", \'thought\'). Commands start with a slash. Little status notes can appear above the box when something in the scene is worth flagging.',
        target: 'play-input',
        view: 'CHAT',
        placement: 'top',
        playFocus: 'none',
        fullTarget: true,
    },
    {
        id: 'chat-done',
        title: 'That is the chat screen',
        body: 'You can open the question mark on Chat anytime to see this walkthrough again. Writing wrappers and prose colors are under Settings → Writing style. Home and Studio each have their own guide.',
        view: 'CHAT',
        placement: 'bottom',
        playFocus: 'none',
    },
];

/**
 * Deep Studio walkthrough. studioFocus opens the right catalog entry before measuring.
 * Written guide: in-app Studio ? panel (Show tour launches these steps).
 * @type {TourStep[]}
 */
export const STUDIO_GUIDE_STEPS = [
    {
        id: 'studio-welcome',
        title: 'Welcome to Studio',
        body: 'Studio is where you write the people, places, and extras that chats can use. The question mark opens a longer written guide, and Show tour walks you through the list and the editors.',
        view: 'STUDIO',
        placement: 'bottom',
    },
    {
        id: 'studio-sidebar',
        title: 'Your library list',
        body: 'The left column lists Characters, Worlds, Techniques, Items, and Tracks. Click a row to open it. Next time you come back, Studio tries to reopen the last thing you were working on.',
        target: 'studio-sidebar',
        view: 'STUDIO',
        placement: 'right',
        fullTarget: true,
    },
    {
        id: 'studio-actions',
        title: 'Making something new',
        body: 'The chips up here start a new character, persona, world, technique, item, or track. Import lives on the + in the top bar (and on Home).',
        target: 'studio-actions',
        view: 'STUDIO',
        placement: 'right',
        fullTarget: true,
    },
    {
        id: 'studio-filters',
        title: 'Finding people',
        body: 'You can search by name and narrow the list to one world. Personas are who you play as. Characters are everyone else in the cast. When the filter is set to All and you are not searching, people are grouped by world.',
        target: 'studio-char-filters',
        view: 'STUDIO',
        studioFocus: 'characters',
        placement: 'right',
        fullTarget: true,
    },
    {
        id: 'studio-editing-context',
        title: 'Shared card or world-only',
        body: 'Global Template is the shared card: name, personality, looks, voice, and openings. A world name keeps gear, vitals, where they are, and world fields in that world only. The sheet still updates the shared card. If you opened someone from a world, this choice may already be locked.',
        target: 'studio-editing-context',
        view: 'STUDIO',
        studioFocus: 'character',
        placement: 'left',
        fullTarget: true,
    },
    {
        id: 'studio-char-form',
        title: 'Filling in a character',
        body: 'On a phone, pick a section (Identity, Story, Vitals, Combat, Generate), fill it in, then Save. Generate runs on the computer’s models. Desktop still uses fold-out sections in one view.',
        target: 'studio-char-panels',
        view: 'STUDIO',
        studioFocus: 'character',
        placement: 'left',
        fullTarget: true,
    },
    {
        id: 'studio-char-toolbar',
        title: 'Saving and checking',
        body: 'Save (and Talk for characters) stay at the top. JSON and file Import/Export are desktop-only; on a phone use sections and Generate instead.',
        target: 'studio-char-toolbar',
        view: 'STUDIO',
        studioFocus: 'character',
        placement: 'left',
        fullTarget: true,
    },
    {
        id: 'studio-world-toolbar',
        title: 'Saving a world',
        body: 'Save World writes the setting, lore, and cast. On a phone, open Identity, World layers, or Generate from the section list. Export and Import files are desktop-only.',
        target: 'studio-world-toolbar',
        view: 'STUDIO',
        studioFocus: 'world',
        placement: 'left',
        fullTarget: true,
    },
    {
        id: 'studio-world-seed',
        title: 'Premise and cast',
        body: 'On the left you can paste a premise and generate with AI, then link people from your library into the cast. When mechanics are on, you can also attach techniques, items, and music.',
        target: 'studio-world-seed',
        view: 'STUDIO',
        studioFocus: 'world',
        placement: 'left',
        fullTarget: true,
    },
    {
        id: 'studio-world-layers',
        title: 'Lore and how it plays',
        body: 'On the right you set the cover and name, turn lore and mechanics on or off, and fill in locations, opening scenes, and lore sections. Those sections are what the chat can look up later.',
        target: 'studio-world-fields',
        view: 'STUDIO',
        studioFocus: 'world',
        placement: 'left',
        fullTarget: true,
    },
    {
        id: 'studio-libraries',
        title: 'Shared extras',
        body: 'Techniques, items, statuses, and tracks live in these shared libraries. Make them here, then attach them to worlds or give them to characters. A chat only sees what that world has allowed.',
        target: 'studio-nav-libraries',
        view: 'STUDIO',
        studioFocus: 'techniques',
        placement: 'right',
    },
    {
        id: 'studio-done',
        title: 'A simple order that works',
        body: 'A comfortable path is: start the world, write lore, add library extras, create people, link the cast, run Lint, then play from Home. Open the question mark anytime for this guide, or read the longer written guide in the docs if you want every detail.',
        view: 'STUDIO',
        placement: 'bottom',
    },
];

/** @type {TourStep[]} */
export const MODELS_GUIDE_STEPS = [
    {
        id: 'models-welcome',
        title: 'Settings',
        body: 'Models is keys, which model does which job, embeddings, and how much past conversation fits in a turn. Look is the theme, the story width and the text. Writing is markers and colors. Prompts is what the engine tells the models. Phone pairs a phone on the same Wi-Fi.',
        view: 'SETTINGS',
        placement: 'bottom',
    },
    {
        id: 'models-keys',
        title: 'API keys',
        body: 'Add a key for OpenAI, Anthropic, Google, OpenRouter, Groq, or another row you use, then press Test. Ollama sits at the bottom if you run models on this computer. Chat needs at least one ready row before it will go.',
        target: 'settings-keys',
        view: 'SETTINGS',
        placement: 'auto',
    },
    {
        id: 'models-assign',
        title: 'Who does which job',
        body: 'Each row is one job. Open it to change the model and fallbacks. Local mode switches live turns to Ollama. Cheaper models picks the thrifty chain. Embeddings and how much past conversation fits in a turn are the closed sections under the jobs.',
        target: 'settings-assign',
        view: 'SETTINGS',
        placement: 'auto',
    },
    {
        id: 'models-look',
        title: 'Look',
        body: 'Theme, story width, text size, font, and button color, for this device only. Save look as a file keeps it, or gives it to somebody. Your own CSS is under the fold.',
        target: 'settings-look',
        view: 'SETTINGS',
        placement: 'auto',
        fullTarget: true,
    },
    {
        id: 'models-writing',
        title: 'Writing style',
        body: 'Wrappers teach the narrator and the play log what signs mean. Empty is unmarked plain text. Defaults are unmarked narration, * for action, " for speech, and \' for thought. Below that, prose colors tint dialogue, thought, action, and emphasis — change them on this device only. Changing wrappers here does not rewrite the open scene — it applies from the next line you send, in every chat.',
        target: 'settings-prose-markers',
        view: 'SETTINGS',
        placement: 'auto',
        fullTarget: true,
    },
    {
        id: 'models-prompts',
        title: 'Prompts',
        body: 'These blocks are the engine instructions for narration, NPC plans, and what gets saved as world state. The question mark on the editor explains each one. Tags in the text stay fixed. A change applies on the next message, in every chat on this computer.',
        target: 'settings-prompts',
        view: 'SETTINGS',
        placement: 'auto',
        fullTarget: true,
    },
    {
        id: 'models-done',
        title: 'What stays in Chat',
        body: 'Scene, clock, weather, chapters, bar colors, and narration length stay in Chat → Look, because they change this session as you edit them. Font size and scene music also live in those side panels. Open the question mark on Settings anytime to walk through this guide again.',
        view: 'SETTINGS',
        placement: 'bottom',
    },
];
