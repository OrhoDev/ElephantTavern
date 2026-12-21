import { beforeEach, describe, expect, it } from 'vitest';
import { ADAPTIVE_SYSTEMS, PROFILE_ADAPTIVE, loadPlayProfile, systemsDifferFromDefault, systemsForProfile } from './playProfile';
import { buildWorldLaunchOverrides } from './deployPrefs';
import { buildQuickDeployOverrides, buildQuickTalkOverrides, persistQuickDeployPrefs } from './playLaunch';
import { isValidPlayerLabel, saveTalkPrefs } from './talkPrefs';

function memoryStorage() {
    const store = {};
    return {
        getItem: (k) => (Object.prototype.hasOwnProperty.call(store, k) ? store[k] : null),
        setItem: (k, v) => {
            store[k] = String(v);
        },
        removeItem: (k) => {
            delete store[k];
        },
        clear: () => {
            Object.keys(store).forEach((k) => delete store[k]);
        },
    };
}

beforeEach(() => {
    globalThis.localStorage = memoryStorage();
});

describe('adaptive play profile', () => {
    it('ignores leftover casual/simulation localStorage', () => {
        localStorage.setItem('et_play_profile', 'simulation');
        expect(loadPlayProfile()).toBe(PROFILE_ADAPTIVE);
        expect(systemsForProfile('simulation')).toEqual(ADAPTIVE_SYSTEMS);
    });

    it('marks advanced overrides as non-default', () => {
        expect(systemsDifferFromDefault(ADAPTIVE_SYSTEMS)).toBe(false);
        expect(systemsDifferFromDefault({ ...ADAPTIVE_SYSTEMS, encounters: false })).toBe(true);
        expect(systemsDifferFromDefault({ ...ADAPTIVE_SYSTEMS, memory: false })).toBe(false);
    });

    it('character DM keeps occupancy off and sandbox Lane R on', () => {
        const s = systemsForProfile(PROFILE_ADAPTIVE, { characterDm: true });
        expect(s.encounters).toBe(false);
        expect(s.referenced_entities).toBe(true);
        expect(s.referenced_entities_semantic).toBe(true);
        expect(s.memory).toBe(true);
        expect(s.analyst).toBe(true);
    });
});

describe('quick world play', () => {
    it('launches when a default persona exists and omits starting_scenario', () => {
        const world = { id: 'ashfall_crossing', display_name: 'Ashfall Crossing', default_scene: 'Crossing Gate' };
        const catalog = {
            personas: [
                { world_id: 'ashfall_crossing', char_key: 'ren', name: 'Ren', type: 'character' },
                { world_id: 'ashfall_crossing', char_key: 'kesh', name: 'Kesh', type: 'character' },
            ],
            library_personas: [{ char_id: 'jordan_reed', name: 'Jordan Reed', is_default: true }],
        };
        const overrides = buildQuickDeployOverrides({ world, catalog, savedSessions: [] });
        expect(overrides).toBeTruthy();
        expect(overrides.play_profile).toBe(PROFILE_ADAPTIVE);
        expect(overrides.user_character).toBe('jordan_reed');
        expect(overrides).not.toHaveProperty('starting_scenario');
        persistQuickDeployPrefs(world, overrides);
        const saved = JSON.parse(localStorage.getItem('et_deploy_prefs'));
        expect(saved.ashfall_crossing.startingScenario).toBe('');
    });

    it('plays the sole world cast member when no persona is needed', () => {
        const world = { id: 'solo', display_name: 'Solo' };
        const catalog = {
            personas: [{ world_id: 'solo', char_key: 'ren', name: 'Ren', type: 'character' }],
            library_personas: [],
        };
        const overrides = buildQuickDeployOverrides({ world, catalog, savedSessions: [] });
        expect(overrides.user_character).toBe('ren');
        expect(overrides).not.toHaveProperty('persona_id');
        expect(overrides).not.toHaveProperty('starting_scenario');
    });

    it('falls back to Customize when no persona or world PC can resolve', () => {
        const world = { id: 'empty_world', display_name: 'Empty' };
        const catalog = { personas: [], library_personas: [] };
        expect(buildQuickDeployOverrides({ world, catalog, savedSessions: [] })).toBeNull();
    });

    it('buildWorldLaunchOverrides never includes starting_scenario', () => {
        const overrides = buildWorldLaunchOverrides({
            world: { id: 'w' },
            personaId: 'p',
            scene: 'Dock',
        });
        expect(overrides).not.toHaveProperty('starting_scenario');
        expect(overrides.play_profile).toBe(PROFILE_ADAPTIVE);
    });
});

describe('quick character talk', () => {
    const persona = { world_id: 'standalone', char_key: 'guild_officer_kesh', name: 'Kesh' };

    it('uses the default library persona and satisfies the DM name gate', () => {
        const catalog = {
            library_personas: [{ char_id: 'jordan_reed', name: 'Jordan Reed', is_default: true }],
        };
        const overrides = buildQuickTalkOverrides({ persona, catalog });
        expect(overrides).toBeTruthy();
        expect(overrides.chat_mode).toBe('character_dm');
        expect(overrides.target_character_id).toBe('guild_officer_kesh');
        expect(overrides.user_character_label).toBe('Jordan Reed');
        expect(isValidPlayerLabel(overrides.user_character_label)).toBe(true);
        expect(overrides).not.toHaveProperty('starting_scenario');
        expect(overrides.systems.encounters).toBe(false);
        expect(overrides.systems.referenced_entities).toBe(true);
        expect(overrides.systems.inventory).toBe(true);
        expect(overrides.systems.memory).toBe(true);
    });

    it('uses last Talk prefs before inventing a name', () => {
        saveTalkPrefs({ personaId: 'alex', playerName: 'Alex' });
        const catalog = {
            library_personas: [
                { char_id: 'alex', name: 'Alex' },
                { char_id: 'jordan_reed', name: 'Jordan Reed', is_default: true },
            ],
        };
        const overrides = buildQuickTalkOverrides({ persona, catalog });
        expect(overrides.user_character).toBe('alex');
        expect(overrides.user_character_label).toBe('Alex');
    });

    it('opens Customize when the name gate cannot be satisfied', () => {
        expect(buildQuickTalkOverrides({ persona, catalog: { library_personas: [] } })).toBeNull();
        saveTalkPrefs({ playerName: 'You' });
        expect(buildQuickTalkOverrides({
            persona,
            catalog: { library_personas: [{ char_id: 'you', name: 'You' }] },
        })).toBeNull();
    });

    it('rejects empty / player / you labels', () => {
        expect(isValidPlayerLabel('')).toBe(false);
        expect(isValidPlayerLabel('player')).toBe(false);
        expect(isValidPlayerLabel('You')).toBe(false);
        expect(isValidPlayerLabel('Jordan')).toBe(true);
    });
});
