/** In-app Studio authoring guide — plain language for world builders. */

export const STUDIO_GUIDE_SECTIONS = [
    {
        id: 'overview',
        title: 'Overview',
        paragraphs: [
            'Studio is where you create the content Play uses: characters, worlds, techniques, items, status effects, bars, and music tracks. What you save here is what a session loads when someone deploys from Home.',
            'Shared definitions live in the library (characters you can reuse, techniques, items, and so on). A world is a specific setting that links those definitions together, adds lore, and sets how the narrator should behave.',
            'Global Template is the shared card. Choosing a world keeps gear, vitals, presence, and world fields local to that setting. Personality, appearance, voice, and openings still save on the shared card either way.',
            'For a full written guide (including wiki-to-content conversion rules), see docs/AUTHORING_GUIDE.md in the repo.',
        ],
    },
    {
        id: 'build-order',
        title: 'Suggested build order',
        paragraphs: [
            'Build in this order so links stay valid:',
        ],
        bullets: [
            'Create the world (slug and display name), then save.',
            'Write lore sections and narrator orders for the world.',
            'Create techniques and items in the library, then link them to the world.',
            'Create characters in the library, grant techniques and starting inventory, then link them into the world cast.',
            'Optionally add status effects, tracks, hard rules, locations, and starting scenarios.',
            'Use Lint on the world editor, save, then Deploy from Home to playtest.',
        ],
    },
    {
        id: 'characters',
        title: 'Characters and personas',
        paragraphs: [
            'Characters are cast members (NPCs or playable world characters). Personas are player identity shells you pick at Deploy as “you”. Personas stay in the library; they are not linked into a world’s cast list.',
            'New character opens a short sheet: name, greeting, tagline, description, portrait, and named relationships. Name is required. Save writes the same character file. Talk opens that character. More opens the full editor.',
            'Name is required. Appearance describes how they look and what they wear; the narrator is told not to invent gear outside appearance and inventory. Personality shapes how they think and react. Speech style and example dialogue are the strongest levers for voice quality.',
            'First message is the default opening line when they start a chat. Starting scenarios are Deploy presets: each has a first message (shown to the player), context (narrator oil until history pushes it out), and optional location.',
            'Goals (agendas) are what they are trying to achieve in play; priority and optional blocking conditions travel into live session agendas. Relationships are named ties to other people. Secrets are private facts injected for NPC intent, not shown as open narration. Hard rules on a character are constraints the referee must not break for that person.',
            'Techniques and inventory use library ids. When you save a character with grants, Studio can add missing ids to the world’s allow-list. World fields appear when the world defines a character schema.',
        ],
    },
    {
        id: 'worlds',
        title: 'Worlds',
        paragraphs: [
            'New world opens a short sheet: a name and one setting paragraph. Save creates the world. Deploy starts play. More opens the full editor.',
            'A world has a slug (folder id) and a display name. The cover image is also used as the Narrator avatar in omniscient world play, so prefer a clear square image.',
            'Layers control what systems run: Mechanics gates combat, techniques, and vitals. Lore retrieval pulls matching world text into the narrator when topics come up.',
            'Narrator orders tell the model what this setting is, what to track, and how to write. Forbidden words block phrases you do not want. Combat labels rename magic, energy, and ultimates for prompts. Opening line is optional session-start copy.',
            'Lore sections are topic blocks (setting, factions, physics, and so on). Put names and keywords players will mention so retrieval can find them. Locations are rooms or sites. The narrator reads the description of the one the scene is in, and you can add who holds it, its house rules, what changes after dark, and the ways out. Starting scenarios are Deploy presets with first message, narrator context, optional location, and cast. Hard rules are enforceable world constraints in hard_rules.json — write testable sentences, not vague tone notes; they are not lore.',
            'Factions are groups with members, goals, allies, and enemies. The narrator reads about the factions of whoever is in the scene. Name a faction as the audience of a secret and every member knows it. Use {{user}} as a member when the player belongs.',
            'Storylines are trouble that builds up with or without the player: Quiet, Signs, Open, Breaking point, then over. Dice and story time move them, and the goals of the people in them pull on the dice. The narrator only gets what somebody could notice; what is behind a storyline goes to those who are part of it. Write as many stages as you like, and the empty ones are written during play. A chat keeps the version it began with. In play, /storyline lists them and can start, push, calm, pause or end one.',
            'Link library characters into the world cast so Deploy can roster them. Link techniques, items, and tracks the world is allowed to use.',
        ],
    },
    {
        id: 'techniques',
        title: 'Techniques',
        paragraphs: [
            'Techniques are named abilities in the shared library. Give each a stable id and a clear name. The description should say what it does, how it works, and its limits, using words players will type so search can find it.',
            'Cost and requirements are shown in prompts and UI. Tags (offensive, movement, and so on) help filtering and retrieval. Mechanics fields can set energy cost, cooldown, status applications, or prerequisites when you need structure beyond free text. Write the description in plain prose: what it is, how it works, the effect, and its limits. Do not use ROOT/MECHANISM labels.',
            'After creating a technique, link its id on the world and grant it on characters who can use it. A world-only patch can override description or costs without changing the library entry for every world.',
        ],
    },
    {
        id: 'items',
        title: 'Items',
        paragraphs: [
            'Items are inventory definitions in the library. Name and description matter for /give, /take, and narration. Prompt blurb is a short visual cue for the model. Slot (for example consumable or weapon) and tags organize the catalog.',
            'Stackable items and default quantity control how they appear when granted. Icons are optional for the play HUD. Put items on a character’s starting inventory and mention worn gear in appearance if it should stay locked in narration.',
            'Link item ids on the world allow-list the same way as techniques.',
        ],
    },
    {
        id: 'statuses',
        title: 'Statuses',
        paragraphs: [
            'Status effects are named conditions the engine and HUD can show (poisoned, shielded, and similar). Description and tags explain what the condition means. Optional mechanics can block techniques, tick over time, adjust stats, or expire after a duration. A tick or adjust can name HP, energy, or an attached bar.',
            'Upload an icon if you want a tile in the play HUD; otherwise initials are used. Statuses live in the library and are applied in play through narration, techniques, or slash commands such as /condition.',
            'Bars are extra pools beside HP and energy. Each bar has a range, a color, and bands. A band is a span of the number, a caption under the meter, and an optional effect: block techniques, or change the bar each turn. Attach up to four on a world from Combat. The engine keeps the number and chooses the band.',
        ],
    },
    {
        id: 'tracks',
        title: 'Tracks',
        paragraphs: [
            'Tracks are background music files in the library. Tag each with combat, social, or downtime. Link track ids on the world for playback.',
            'Audio is device-local in Play; pairing and BGM preferences live under Settings and the play Sampling / Sound panels.',
        ],
    },
    {
        id: 'mistakes',
        title: 'Common mistakes',
        paragraphs: [
            'If a technique or item never appears in play, check three places: it exists in the library, the world allow-list includes its id, and the character is granted it where needed.',
            'Renaming a character file or id without updating links breaks Deploy and commands that look up by name. Prefer stable ids.',
            'Vague hard rules (“feel realistic”) do not give the referee something to enforce. Prefer concrete constraints (“characters cannot fly unless a technique grants flight”).',
            'After large lore edits, save the world so retrieval indexes refresh. A parked or new Deploy is the safest way to load big JSON changes into a live session.',
            'Portraits and covers look soft in chat when the source image is tiny. Prefer square images at least 256×256.',
        ],
    },
];
