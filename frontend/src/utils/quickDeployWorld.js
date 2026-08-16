import { ADAPTIVE_SYSTEMS, PROFILE_ADAPTIVE } from './playProfile';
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
