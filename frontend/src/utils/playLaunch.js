import { ADAPTIVE_SYSTEMS, DM_SYSTEMS, PROFILE_ADAPTIVE } from './playProfile';
import {
    buildWorldLaunchOverrides,
    defaultSceneForWorld,
    loadDeployPrefs,
    pickDefaultPersona,
    pickDefaultWorldPc,
    pickSoleCastMember,
    saveDeployPrefs,
    sanitizeSceneLabel,
    worldCastFromCatalog,
} from './deployPrefs';
import { isValidPlayerLabel, loadTalkPrefs } from './talkPrefs';

/**
 * Build launch overrides for one-click world play.
 * Returns null if no persona or world PC can be resolved (caller should open deploy wizard).
 */
export function buildQuickDeployOverrides({
    world,
    catalog,
    savedSessions,
    personaIdOverride,
}) {
    const libraryPersonas = catalog?.library_personas || [];
    const wid = String(world?.id || '').toLowerCase();
    const prefs = loadDeployPrefs(wid);
    const cast = worldCastFromCatalog(catalog, wid);
    const scene = defaultSceneForWorld(world, prefs);
    const npcKeys = Array.isArray(prefs.npcKeys) ? prefs.npcKeys : [];

    const pcWorldCharId = pickDefaultWorldPc(cast, prefs) || pickSoleCastMember(cast);
    if (pcWorldCharId) {
        return buildWorldLaunchOverrides({
            world,
            pcWorldCharId,
            npcKeys,
            scene,
            playProfile: PROFILE_ADAPTIVE,
            systems: { ...ADAPTIVE_SYSTEMS },
        });
    }

    const personaId = personaIdOverride
        || pickDefaultPersona(libraryPersonas, wid, savedSessions, prefs, world?.demo_persona_id || null);

    if (!personaId) return null;

    return buildWorldLaunchOverrides({
        world,
        personaId,
        npcKeys,
        scene,
        playProfile: PROFILE_ADAPTIVE,
        systems: { ...ADAPTIVE_SYSTEMS },
    });
}

export function persistQuickDeployPrefs(world, overrides, { npcKeys } = {}) {
    const wid = String(world?.id || '').toLowerCase();
    if (!wid) return;
    const pcKey = String(overrides?.user_character || '').trim().toLowerCase();
    const personaId = String(overrides?.persona_id || '').trim().toLowerCase();
    const playingWorldChar = pcKey && personaId !== pcKey;

    if (playingWorldChar) {
        saveDeployPrefs(wid, {
            pcSource: 'world_character',
            shellKey: pcKey,
            personaId: null,
            scene: sanitizeSceneLabel(overrides.scene, world) || overrides.scene,
            npcKeys: npcKeys || overrides.characters?.filter((c) => c !== pcKey) || [],
            startingScenario: '',
            startingScenarioKey: 'custom',
        });
        return;
    }

    if (!personaId) return;
    saveDeployPrefs(wid, {
        pcSource: 'persona',
        personaId,
        shellKey: null,
        scene: sanitizeSceneLabel(overrides.scene, world) || overrides.scene,
        npcKeys: npcKeys || overrides.characters?.filter((c) => c !== personaId) || [],
        startingScenario: '',
        startingScenarioKey: 'custom',
    });
}

function personaIdOf(entry) {
    return String(entry?.char_id || entry?.char_key || '').trim().toLowerCase();
}

function slugifyPlayerKey(name) {
    return String(name || '')
        .trim()
        .toLowerCase()
        .replace(/[^a-z0-9]+/g, '_')
        .replace(/^_+|_+$/g, '')
        .slice(0, 48);
}

function pickTalkIdentity(libraryPersonas, prefs) {
    const list = Array.isArray(libraryPersonas) ? libraryPersonas : [];
    const has = (id) => list.some((p) => personaIdOf(p) === String(id || '').trim().toLowerCase());
    const nameOf = (id) => {
        const row = list.find((p) => personaIdOf(p) === String(id || '').trim().toLowerCase());
        return String(row?.name || '').trim();
    };

    const fromPrefsId = String(prefs?.personaId || '').trim().toLowerCase();
    if (fromPrefsId && has(fromPrefsId)) {
        const nm = nameOf(fromPrefsId) || String(prefs?.playerName || '').trim();
        if (isValidPlayerLabel(nm)) {
            return { personaId: fromPrefsId, playerName: nm };
        }
    }

    const savedName = String(prefs?.playerName || '').trim();
    if (isValidPlayerLabel(savedName)) {
        return { personaId: '', playerName: savedName };
    }

    const defaultPersona = list.find((p) => p.is_default || p.default_persona);
    if (defaultPersona) {
        const id = personaIdOf(defaultPersona);
        const nm = String(defaultPersona.name || '').trim();
        if (id && isValidPlayerLabel(nm)) {
            return { personaId: id, playerName: nm };
        }
    }

    if (list.length === 1) {
        const id = personaIdOf(list[0]);
        const nm = String(list[0]?.name || '').trim();
        if (id && isValidPlayerLabel(nm)) {
            return { personaId: id, playerName: nm };
        }
    }

    return null;
}

/**
 * One-click Character DM launch. Returns null when the player name cannot
 * satisfy the Character DM name gate (empty / player / you) — caller opens Customize.
 * Never sends starting_scenario.
 */
export function buildQuickTalkOverrides({ persona, catalog }) {
    const targetKey = String(persona?.char_key || persona?.char_id || persona?.name || '')
        .trim()
        .toLowerCase();
    const sourceWorld = String(persona?.world_id || '').trim().toLowerCase() || 'standalone';
    if (!targetKey) return null;

    const identity = pickTalkIdentity(catalog?.library_personas || [], loadTalkPrefs());
    if (!identity || !isValidPlayerLabel(identity.playerName)) return null;

    const playerKey = identity.personaId || slugifyPlayerKey(identity.playerName);
    if (!playerKey || ['you', 'player'].includes(playerKey)) return null;

    const charName = String(persona?.name || targetKey).trim() || targetKey;
    return {
        world: sourceWorld,
        user_character: playerKey,
        user_character_label: identity.playerName,
        characters: [],
        persona_id: identity.personaId || null,
        chat_mode: 'character_dm',
        target_character_id: targetKey,
        target_world_id: sourceWorld,
        scene: 'Open scene',
        session_label: `${charName}, chat`,
        use_inventory: true,
        systems: { ...DM_SYSTEMS },
        play_profile: PROFILE_ADAPTIVE,
        skipRosterCheck: true,
    };
}
