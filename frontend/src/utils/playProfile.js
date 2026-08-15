const LS_PLAY_PROFILE = 'et_play_profile';

export const PROFILE_CASUAL = 'casual';
export const PROFILE_SIMULATION = 'simulation';

/** Default flagship — depth on, semantic Lane R off. */
export const CASUAL_SYSTEMS = {
    inventory: true,
    techniques: true,
    npc_intent: true,
    rules_validation: true,
    analyst: true,
    analyst_fast_path: false,
    memory: true,
    encounters: true,
    referenced_entities: true,
    referenced_entities_semantic: false,
};

/** Author lab — same base; semantic optional in Deployment. */
export const SIMULATION_SYSTEMS = {
    ...CASUAL_SYSTEMS,
    referenced_entities_semantic: false,
};

/** Character DM sandbox — no shared Lane R catalog, no occupancy arrivals. */
export const DM_SYSTEMS = {
    ...CASUAL_SYSTEMS,
    encounters: false,
    referenced_entities: false,
    referenced_entities_semantic: false,
};

export function loadPlayProfile() {
    try {
        const raw = localStorage.getItem(LS_PLAY_PROFILE);
        if (raw === PROFILE_SIMULATION) return PROFILE_SIMULATION;
    } catch {
        /* ignore */
    }
    return PROFILE_CASUAL;
}

export function savePlayProfile(profile) {
    try {
        const p = profile === PROFILE_SIMULATION ? PROFILE_SIMULATION : PROFILE_CASUAL;
        localStorage.setItem(LS_PLAY_PROFILE, p);
    } catch {
        /* ignore */
    }
}

export function systemsForProfile(profile, { characterDm = false } = {}) {
    if (characterDm) return { ...DM_SYSTEMS };
    if (profile === PROFILE_SIMULATION) return { ...SIMULATION_SYSTEMS };
    return { ...CASUAL_SYSTEMS };
}

export function isSimulationProfile(profile) {
    return profile === PROFILE_SIMULATION;
}
