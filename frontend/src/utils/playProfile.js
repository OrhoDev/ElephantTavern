const LS_PLAY_PROFILE = 'et_play_profile';

export const PROFILE_ADAPTIVE = 'adaptive';
/** @deprecated Legacy alias — same systems as adaptive. */
export const PROFILE_CASUAL = 'casual';
/** @deprecated Legacy alias — same systems as adaptive. */
export const PROFILE_SIMULATION = 'simulation';

/** Product cores — always on; not user-offable in Deploy / Look. */
export const CORE_SYSTEM_KEYS = [
    'memory',
    'analyst',
    'referenced_entities',
    'referenced_entities_semantic',
];

/** Supplemental bools players may toggle. */
export const SUPPLEMENTAL_SYSTEM_BOOL_KEYS = [
    'inventory',
    'inventory_emergent',
    'techniques',
    'npc_intent',
    'rules_validation',
    'encounters',
    'story_choices',
    'rolls',
    'scene_plan',
    'social_stage',
    'analyst_strict',
    'analyst_fast_path',
];

/** Full-engine default — cores on (incl. semantic Lane R); extras opt-in/out. */
export const ADAPTIVE_SYSTEMS = {
    inventory: true,
    inventory_emergent: true,
    techniques: true,
    npc_intent: true,
    rules_validation: true,
    analyst: true,
    analyst_fast_path: false,
    analyst_strict: false,
    memory: true,
    encounters: true,
    encounter_max_arrivals: 2,
    encounter_cooldown_turns: 8,
    referenced_entities: true,
    referenced_entities_semantic: true,
    story_choices: false,
    rolls: false,
    scene_plan: false,
    social_stage: true,
};

/** @deprecated Use ADAPTIVE_SYSTEMS. */
export const CASUAL_SYSTEMS = ADAPTIVE_SYSTEMS;
/** @deprecated Use ADAPTIVE_SYSTEMS. */
export const SIMULATION_SYSTEMS = ADAPTIVE_SYSTEMS;

/** Character DM sandbox — occupancy off; cores stay on. */
export const DM_SYSTEMS = {
    ...ADAPTIVE_SYSTEMS,
    encounters: false,
    referenced_entities: true,
    referenced_entities_semantic: true,
};

export function loadPlayProfile() {
    return PROFILE_ADAPTIVE;
}

export function savePlayProfile(_profile) {
    try {
        localStorage.setItem(LS_PLAY_PROFILE, PROFILE_ADAPTIVE);
    } catch {
        /* ignore */
    }
}

export function systemsForProfile(_profile, { characterDm = false } = {}) {
    if (characterDm) return { ...DM_SYSTEMS };
    return { ...ADAPTIVE_SYSTEMS };
}

export function isSimulationProfile(_profile) {
    return false;
}

export function applyCoreSystems(systems) {
    if (!systems || typeof systems !== 'object') return systems;
    CORE_SYSTEM_KEYS.forEach((key) => {
        systems[key] = true;
    });
    return systems;
}

/** Dirty only when a supplemental bool/int differs from the adaptive default. */
export function systemsDifferFromDefault(systems, { characterDm = false } = {}) {
    const base = systemsForProfile(PROFILE_ADAPTIVE, { characterDm });
    const cur = systems && typeof systems === 'object' ? systems : {};
    const boolDirty = SUPPLEMENTAL_SYSTEM_BOOL_KEYS.some(
        (key) => Boolean(cur[key]) !== Boolean(base[key]),
    );
    if (boolDirty) return true;
    if (!characterDm) {
        if (Number(cur.encounter_max_arrivals ?? base.encounter_max_arrivals)
            !== Number(base.encounter_max_arrivals)) {
            return true;
        }
        if (Number(cur.encounter_cooldown_turns ?? base.encounter_cooldown_turns)
            !== Number(base.encounter_cooldown_turns)) {
            return true;
        }
    }
    return false;
}

/** Build a supplemental-only patch object from a full systems dict. */
export function supplementalSystemsPatch(systems) {
    const src = systems && typeof systems === 'object' ? systems : {};
    const out = {};
    SUPPLEMENTAL_SYSTEM_BOOL_KEYS.forEach((key) => {
        if (Object.prototype.hasOwnProperty.call(src, key)) {
            out[key] = Boolean(src[key]);
        }
    });
    if (src.encounter_max_arrivals != null) {
        out.encounter_max_arrivals = Number(src.encounter_max_arrivals) || 0;
    }
    if (src.encounter_cooldown_turns != null) {
        out.encounter_cooldown_turns = Number(src.encounter_cooldown_turns) || 0;
    }
    return out;
}

/**
 * Player-facing labels + blurbs for supplemental system toggles.
 * Keys stay engine-facing; labels avoid internal jargon where possible.
 */
export const SYSTEM_TOGGLE_META = {
    inventory: {
        label: 'Inventory',
        blurb: 'Track gear and require catalog items for pickups and use.',
    },
    inventory_emergent: {
        label: 'Off-catalog items',
        blurb: 'Allow one-off props invented in play when Studio has no match.',
    },
    techniques: {
        label: 'Techniques',
        blurb: 'Catalog moves, cooldowns, and combat actions.',
    },
    npc_intent: {
        label: 'NPC planner',
        blurb: 'Decides what NPCs try next in a fight, and whether somebody tells you a secret (extra model call).',
    },
    rules_validation: {
        label: 'Rules check',
        blurb: 'Enforce hard rules after each turn when they apply.',
    },
    analyst_strict: {
        label: 'Wait for save',
        blurb: 'Block the next turn until memory has finished writing. Slower, tighter.',
    },
    analyst_fast_path: {
        label: 'Skip quiet Analyst',
        blurb: 'Skip Analyst on short, action-free turns. Off when Wait for save is on.',
    },
    story_choices: {
        label: 'Story choices',
        blurb: 'After a scene, offer a few next lines. Extra model call; not world state.',
    },
    rolls: {
        label: 'Dice',
        blurb: 'When an action could really fail, the app rolls and the narrator writes that result (extra model call). The odds are in Tuning.',
    },
    scene_plan: {
        label: 'Scene plan',
        blurb: 'Quiet beat outline before narration. Extra model call; not world state.',
    },
    social_stage: {
        label: 'Social promises',
        blurb: 'Inject open promises and legal Talk tags; the narrator still picks the take.',
    },
    encounters: {
        label: 'Site encounters',
        blurb: 'The narrator hears who is usually at a place, and decides who is really there.',
    },
    encounter_max_arrivals: {
        label: 'People per place',
        blurb: 'How many of them the narrator hears about on one visit.',
    },
    encounter_cooldown_turns: {
        label: 'Encounter cooldown',
        blurb: 'Turns before the narrator hears about the people of another place.',
    },
};

/** Order shown in Deploy / Look Systems grids. */
export const SYSTEM_TOGGLE_ORDER = [
    'inventory',
    'inventory_emergent',
    'techniques',
    'npc_intent',
    'rules_validation',
    'analyst_strict',
    'analyst_fast_path',
    'story_choices',
    'rolls',
    'scene_plan',
    'social_stage',
    'encounters',
];
