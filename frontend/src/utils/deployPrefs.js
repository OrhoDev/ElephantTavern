import { ADAPTIVE_SYSTEMS, PROFILE_ADAPTIVE } from './playProfile';
import { atmosphereFieldsFromDeploy } from './chronoBand';

export const LS_DEPLOY_PREFS = 'et_deploy_prefs';

function personaIdOf(entry) {
    return String(entry?.char_id || entry?.char_key || '').trim().toLowerCase();
}

export function loadAllDeployPrefs() {
    try {
        const raw = JSON.parse(localStorage.getItem(LS_DEPLOY_PREFS) || '{}');
        return raw && typeof raw === 'object' ? raw : {};
    } catch {
        return {};
    }
}

export function loadDeployPrefs(worldId) {
    const wid = String(worldId || '').trim().toLowerCase();
    if (!wid) return {};
    const all = loadAllDeployPrefs();
    const row = all[wid];
    return row && typeof row === 'object' ? row : {};
}

export function saveDeployPrefs(worldId, patch) {
    const wid = String(worldId || '').trim().toLowerCase();
    if (!wid) return;
    try {
        const all = loadAllDeployPrefs();
        const prev = all[wid] && typeof all[wid] === 'object' ? all[wid] : {};
        all[wid] = { ...prev, ...patch, updatedAt: Date.now() };
        localStorage.setItem(LS_DEPLOY_PREFS, JSON.stringify(all));
    } catch {
        /* ignore */
    }
}

export function worldCastFromCatalog(catalog, worldId) {
    const wid = String(worldId || '').trim().toLowerCase();
    return (catalog?.personas || [])
        .filter((r) => String(r.world_id || '').toLowerCase() === wid)
        .filter((r) => String(r.type || '').toLowerCase() !== 'persona');
}

export function pickDefaultWorldPc(cast, prefs) {
    const rows = Array.isArray(cast) ? cast : [];
    const has = (id) => rows.some(
        (c) => String(c.char_key || c.char_id || '').trim().toLowerCase() === String(id || '').trim().toLowerCase(),
    );
    if (prefs?.pcSource === 'world_character') {
        const shell = String(prefs?.shellKey || '').trim().toLowerCase();
        if (shell && has(shell)) return shell;
    }
    return null;
}

/** When there is exactly one cast member and no persona, default to playing them. */
export function pickSoleCastMember(cast) {
    const rows = Array.isArray(cast) ? cast : [];
    if (rows.length !== 1) return null;
    return String(rows[0]?.char_key || rows[0]?.char_id || '').trim().toLowerCase() || null;
}

export function pickDefaultPersona(libraryPersonas, worldId, savedSessions, prefs, demoPersonaId) {
    const list = Array.isArray(libraryPersonas) ? libraryPersonas : [];
    const has = (id) => list.some((p) => personaIdOf(p) === String(id || '').trim().toLowerCase());

    const fromPrefs = prefs?.personaId;
    if (fromPrefs && has(fromPrefs)) return String(fromPrefs).trim().toLowerCase();

    const globalDefault = list.find((p) => p.is_default || p.default_persona);
    if (globalDefault) {
        const id = personaIdOf(globalDefault);
        if (id) return id;
    }

    if (demoPersonaId && has(demoPersonaId)) return String(demoPersonaId).trim().toLowerCase();

    const wid = String(worldId || '').trim().toLowerCase();
    for (const s of savedSessions || []) {
        if (String(s?.world || '').toLowerCase() !== wid) continue;
        const pid = String(s?.persona_id || s?.metadata?.persona_id || '').trim().toLowerCase();
        if (pid && has(pid)) return pid;
    }

    if (list.length === 1) return personaIdOf(list[0]);
    return null;
}

export function sessionsForWorld(savedSessions, worldId) {
    const wid = String(worldId || '').trim().toLowerCase();
    return (savedSessions || []).filter((s) => String(s?.world || '').toLowerCase() === wid);
}

/** Reject intro prose or other non-location strings saved as scene labels. */
export function sanitizeSceneLabel(scene, world = {}) {
    const raw = String(scene || '').trim();
    if (!raw) return '';
    const intro = String(world?.intro_message || '').trim();
    if (intro && (raw === intro || intro.includes(raw) || raw.includes(intro.slice(0, 48)))) {
        return '';
    }
    if (raw.length > 80) return '';
    if (/\.\s+\S/.test(raw)) return '';
    return raw;
}

export function defaultSceneForWorld(world, prefs) {
    const fromPrefs = sanitizeSceneLabel(prefs?.scene, world);
    if (fromPrefs) return fromPrefs;
    const defaultScene = String(world?.default_scene || world?.demo_scene || '').trim();
    if (defaultScene) return defaultScene;
    const display = String(world?.display_name || '').trim();
    if (display) return display;
    if (String(world?.id || '').toLowerCase() === 'ashfall_crossing') {
        return 'Crossing Gate';
    }
    return 'Open scene';
}

export function buildWorldLaunchOverrides({
    world,
    personaId,
    pcWorldCharId,
    npcKeys = [],
    scene,
    playProfile = PROFILE_ADAPTIVE,
    systems = ADAPTIVE_SYSTEMS,
}) {
    const wid = String(world?.id || '').toLowerCase();
    const personaKey = String(personaId || '').trim().toLowerCase();
    const pcKey = String(pcWorldCharId || '').trim().toLowerCase();
    const npcList = [...new Set((npcKeys || []).map((k) => String(k).trim().toLowerCase()).filter(Boolean))];
    const atmosphere = atmosphereFieldsFromDeploy(loadDeployPrefs(wid));

    if (pcKey) {
        const roster = [...new Set([pcKey, ...npcList].filter((k) => k && k !== pcKey))];
        return {
            world: wid,
            user_character: pcKey,
            characters: [pcKey, ...roster],
            scene: String(scene || 'Open scene').trim() || 'Open scene',
            use_inventory: Boolean(systems.inventory),
            systems,
            play_profile: playProfile,
            skipRosterCheck: true,
            ...atmosphere,
        };
    }

    return {
        world: wid,
        user_character: personaKey,
        characters: [...new Set([personaKey, ...npcList].filter(Boolean))],
        persona_id: personaKey,
        scene: String(scene || 'Open scene').trim() || 'Open scene',
        use_inventory: Boolean(systems.inventory),
        systems,
        play_profile: playProfile,
        skipRosterCheck: true,
        ...atmosphere,
    };
}

export function deployPlayerLabel(catalog, worldId, prefs) {
    const p = prefs && typeof prefs === 'object' ? prefs : {};
    if (p.pcSource === 'world_character' && p.shellKey) {
        const cast = worldCastFromCatalog(catalog, worldId);
        const row = cast.find(
            (c) => String(c.char_key || '').trim().toLowerCase() === String(p.shellKey).trim().toLowerCase(),
        );
        return String(row?.name || p.shellKey || '').trim();
    }
    return personaLabel(catalog?.library_personas, p.personaId);
}

export function personaLabel(libraryPersonas, personaId) {
    const pid = String(personaId || '').trim().toLowerCase();
    const row = (libraryPersonas || []).find((p) => personaIdOf(p) === pid);
    return String(row?.name || pid || '').trim();
}
