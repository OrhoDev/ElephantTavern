const LS_PLAY_PROFILE = 'et_play_profile';

export const PROFILE_ADAPTIVE = 'adaptive';
/** @deprecated Legacy alias — same systems as adaptive. */
export const PROFILE_CASUAL = 'casual';
/** @deprecated Legacy alias — same systems as adaptive. */
export const PROFILE_SIMULATION = 'simulation';

/** Full-engine default — depth on, semantic Lane R off. */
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
    referenced_entities_semantic: false,
    story_choices: false,
    scene_plan: false,
    social_stage: true,
};

/** @deprecated Use ADAPTIVE_SYSTEMS. */
export const CASUAL_SYSTEMS = ADAPTIVE_SYSTEMS;
/** @deprecated Use ADAPTIVE_SYSTEMS. */
export const SIMULATION_SYSTEMS = ADAPTIVE_SYSTEMS;

/** Character DM sandbox — occupancy off; sandbox Lane R and memory stay on. */
export const DM_SYSTEMS = {
    ...ADAPTIVE_SYSTEMS,
    encounters: false,
    referenced_entities: true,
    referenced_entities_semantic: false,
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

export function systemsDifferFromDefault(systems, { characterDm = false } = {}) {
    const base = systemsForProfile(PROFILE_ADAPTIVE, { characterDm });
    const cur = systems && typeof systems === 'object' ? systems : {};
    return Object.keys(base).some((key) => Boolean(cur[key]) !== Boolean(base[key]));
}
