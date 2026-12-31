import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import GhostButton from '../components/ui/GhostButton';
import PrimaryButton from '../components/ui/PrimaryButton';
import InteractiveItem from '../components/ui/InteractiveItem';
import NarrativeSeed from './components/NarrativeSeed';
import SchemaEditor from './components/SchemaEditor';
import LoreSectionsEditor, { loreSectionsFromWorldRules } from './components/LoreSectionsEditor';
import LocationsEditor, { normalizeLocationFormRows, serializeLocationsForSave } from './components/LocationsEditor';
import FactionsEditor, { normalizeFactionRows, serializeFactionsForSave } from './components/FactionsEditor';
import StorylinesEditor, { normalizeStorylineRows, serializeStorylinesForSave } from './components/StorylinesEditor';
import SecretsEditor, { normalizeSecretFormRows, serializeSecretsForSave } from './components/SecretsEditor';
import ScenariosEditor from './components/ScenariosEditor';
import HardRulesEditor, { normalizeHardRuleFormRows } from './components/HardRulesEditor';
import EntityTriggersEditor from './components/EntityTriggersEditor';
import WorldSimulationPanel, { WorldLoreLayersPanel, simulationFromConfig, configPatchFromSimulation } from './components/WorldSimulationPanel';
import ArchitectJsonImportBar, { JsonToggleButton, JsonEditorPane } from './components/JsonPasteImport';
import { STUDIO_TOOLBAR_BTN_CLASS } from './utils/studioToolbarButton';
import { linkCharacter, saveCharacterRecord } from './utils/characterRecords';
import ArchitectPendingPanel from './components/ArchitectPendingPanel';
import StudioBanner from './components/StudioBanner';
import StudioIntegrityBanner from './components/StudioIntegrityBanner';
import { fixLintIssue as runLintFix } from './lintFixes';
import StudioPanelGroup from './components/StudioPanelGroup';
import { FieldLabel } from './components/StudioHint';
import {
    applyWorldDraftToSimulation,
    loreSectionsFromAnalyst,
    loreSectionsFromJson,
    mergeLoreSectionRows,
    normalizeCharacterSchemaRows,
    normalizeCharacterSuggestion,
    normalizeItemSuggestion,
    normalizeLocationSuggestion,
    normalizeTechniqueSuggestion,
    postWorldJsonLayer,
    resolveItemJsonDraft,
    resolveTechniqueJsonDraft,
    validateConfigImport,
    validateLoreImport,
    WORLD_JSON_EXAMPLES,
    jsonEditorValue,
    worldDraftFromAnalyst,
    worldDraftHasContent,
    worldImportNotice,
} from './utils/_worldImport';
import { importSummary, postBulkLink, postLibraryImport } from './utils/jsonBulk';
import { sanitizeStartingScenariosForSave, normalizeScenarioCharacters } from './utils/startingScenarios';
import EntityCombobox from '../components/ui/EntityCombobox';
import CoverUpload from './components/CoverUpload';
import CustomSelect from '../components/ui/CustomSelect';
import { Icons } from '../components/ui/Icons';
import { EtRow, EtRowItem, EtRowLine, EtRowList } from '../components/ui/EtRow';
import StudioCharacterRow from './components/StudioCharacterRow';
import { useNarrowLayout } from '../hooks/useNarrowLayout';
import StudioMobileSectionNav from './StudioMobileSectionNav';

const WORLD_MOBILE_SECTIONS = [
    { id: 'identity', label: 'Identity' },
    { id: 'layers', label: 'World layers' },
    { id: 'generate', label: 'Generate' },
];
import { useNotifications } from '../context/NotificationContext';
import { nameId, worldId as idForWorld } from '../utils/nameId';

function worldSeedFromRules(wr) {
    if (!wr || typeof wr !== 'object') return '';
    const parts = [];
    if (wr.sections && typeof wr.sections === 'object') {
        for (const v of Object.values(wr.sections)) {
            if (typeof v === 'string' && v.trim()) parts.push(v.trim());
        }
    }
    for (const [k, v] of Object.entries(wr)) {
        if (k === 'sections') continue;
        if (typeof v === 'string' && v.trim()) parts.push(`${k}:\n${v.trim()}`);
    }
    return parts.join('\n\n---\n\n');
}

/** Same folding as merge_world_lore_sections: lower, spaces to _, then letters/digits/_. */
function canonicalLoreSectionKey(key) {
    const folded = String(key || '').trim().toLowerCase().replace(/ /g, '_');
    let out = '';
    for (const ch of folded) {
        if (ch === '_' || /^[\p{L}\p{N}]$/u.test(ch)) out += ch;
    }
    return out;
}

/**
 * Kept rows go out as the form has them. A key that was loaded (or last
 * written) and is no longer in the form is sent as "" so the server clears
 * it. Keys this editor never had are omitted — the server keeps those.
 */
function loreSectionsForSave(rows, loadedKeys) {
    const kept = (Array.isArray(rows) ? rows : []).filter((row) => String(row?.key || '').trim());
    const present = new Set();
    for (const row of kept) {
        const norm = canonicalLoreSectionKey(row.key);
        if (norm) present.add(norm);
    }
    const cleared = [];
    const seen = new Set();
    for (const key of loadedKeys || []) {
        const trimmed = String(key || '').trim();
        const norm = canonicalLoreSectionKey(trimmed);
        if (!norm || present.has(norm) || seen.has(norm)) continue;
        seen.add(norm);
        cleared.push({ key: trimmed, text: '' });
    }
    return cleared.length ? [...kept, ...cleared] : kept;
}

function loadedLoreSectionKeys(rows) {
    const keys = [];
    const seen = new Set();
    for (const row of rows || []) {
        const trimmed = String(row?.key || '').trim();
        const norm = canonicalLoreSectionKey(trimmed);
        if (!norm || seen.has(norm) || !String(row?.text ?? '').trim()) continue;
        seen.add(norm);
        keys.push(trimmed);
    }
    return keys;
}

function provisionErrorMessage(errors, fallback) {
    const parts = [];
    for (const err of Array.isArray(errors) ? errors : []) {
        if (typeof err === 'string') {
            const text = err.trim();
            if (text) parts.push(text);
            continue;
        }
        if (!err || typeof err !== 'object') continue;
        const name = String(err.name || '').trim();
        const message = String(err.error || err.detail || err.message || '').trim();
        if (name && message) parts.push(`${name}: ${message}`);
        else if (message) parts.push(message);
        else if (name) parts.push(name);
    }
    return parts.length ? parts.join('; ') : fallback;
}

function pendingRowsAfterProvision(rows, created) {
    const pool = [...(rows || [])];
    for (const entry of created || []) {
        const createdId = String(entry?.id || '').trim();
        const createdName = String(entry?.name || '').trim().toLowerCase();
        const idx = pool.findIndex((row) => {
            const id = String(row?.id || '').trim();
            const name = String(row?.name || '').trim().toLowerCase();
            if (createdId && id && id === createdId) return true;
            return Boolean(createdName && name && name === createdName);
        });
        if (idx >= 0) pool.splice(idx, 1);
    }
    return pool;
}

export default function WorldEditor({
    apiBase,
    worldId,
    isNewWorld = false,
    notify,
    onWorldCreated,
    onCancelNewWorld,
    /** After successful world folder delete (parent clears selection). */
    onWorldDeleted,
    allCharacters,
    onSelectCharacter,
    onDirtyChange,
    onSchemaSaved,
    focusTechniquesToken = 0,
    focusTracksToken = 0,
}) {
    const { confirm: modalConfirm } = useNotifications();
    const base = apiBase.replace(/\/$/, '');
    const techScrollRef = useRef(null);
    const lastTechCount = useRef(0);
    const trackScrollRef = useRef(null);
    const lastTrackCount = useRef(0);
    const [seed, setSeed] = useState('');
    const [displayName, setDisplayName] = useState('');
    const [mechanics, setMechanics] = useState(false);
    const [lore, setLore] = useState(true);
    const [schemaRows, setSchemaRows] = useState([]);
    // The saved world has fields, so an emptied list must be sent too.
    const hadSchemaRef = useRef(false);
    const [techniques, setTechniques] = useState({});
    const [techniqueIds, setTechniqueIds] = useState([]);
    const [items, setItems] = useState({});
    const [itemIds, setItemIds] = useState([]);
    const [coverImage, setCoverImage] = useState('');
    const [introMessage, setIntroMessage] = useState('');
    const [architectBusy, setArchitectBusy] = useState(false);
    const [architectStatus, setArchitectStatus] = useState('');
    const [architectErr, setArchitectErr] = useState('');
    const [pendingArchitectSections, setPendingArchitectSections] = useState([]);
    const [pendingWorldDraft, setPendingWorldDraft] = useState(null);
    const [techniqueSuggest, setTechniqueSuggest] = useState([]);
    const [itemSuggest, setItemSuggest] = useState([]);
    const [locationSuggest, setLocationSuggest] = useState([]);
    const [characterSuggest, setCharacterSuggest] = useState([]);
    const [pendingCharacterProvision, setPendingCharacterProvision] = useState([]);
    const provisionedCharKeysRef = useRef(new WeakMap());
    const [applyArchitectBusy] = useState(false);
    const [schemaSuggest, setSchemaSuggest] = useState([]);
    const [schemaBanner] = useState('');
    const techniquesRef = useRef(null);
    const itemsRef = useRef(null);
    const mechanicsRef = useRef(mechanics);
    const loreRef = useRef(lore);
    const tracksSectionRef = useRef(null);
    const [, setTracks] = useState([]);
    const [trackIds, setTrackIds] = useState([]);
    const [worldCharIds, setWorldCharIds] = useState([]);
    const [worldSlugDraft, setWorldSlugDraft] = useState('');
    const [createBusy, setCreateBusy] = useState(false);
    const provisionedWorldIdRef = useRef('');
    const narrow = useNarrowLayout();
    const [mobileSection, setMobileSection] = useState(null);
    const [jsonMode, setJsonMode] = useState(false);
    const [jsonText, setJsonText] = useState('');
    const [jsonErr, setJsonErr] = useState('');
    const [simulation, setSimulation] = useState(() => simulationFromConfig({}));
    const [loreSections, setLoreSections] = useState([]);
    const [locationRows, setLocationRows] = useState([]);
    const [secretRows, setSecretRows] = useState([]);
    const [factionRows, setFactionRows] = useState([]);
    const [storylineRows, setStorylineRows] = useState([]);
    const [scenarioRows, setScenarioRows] = useState([]);
    const [hardRuleRows, setHardRuleRows] = useState([]);
    const [lintIssues, setLintIssues] = useState([]);
    const [lintBusy, setLintBusy] = useState(false);
    const [worldLoreData, setWorldLoreData] = useState({});
    const [techniquePatches, setTechniquePatches] = useState({});
    const [itemPatches, setItemPatches] = useState({});
    const [techJsonMode, setTechJsonMode] = useState(false);
    const [techJsonText, setTechJsonText] = useState('');
    const [techJsonErr, setTechJsonErr] = useState('');
    const [itemJsonMode, setItemJsonMode] = useState(false);
    const [itemJsonText, setItemJsonText] = useState('');
    const [itemJsonErr, setItemJsonErr] = useState('');
    const [exportBusy, setExportBusy] = useState(false);
    const [importBusy, setImportBusy] = useState(false);
    const importFileRef = useRef(null);
    const [saveState, setSaveState] = useState('');
    const [loadFailed, setLoadFailed] = useState(false);
    const [worldLoadError, setWorldLoadError] = useState('');
    const [pendingTechniqueCatalog, setPendingTechniqueCatalog] = useState({});
    const [pendingTechniqueProvision, setPendingTechniqueProvision] = useState([]);
    const [pendingItemCatalog, setPendingItemCatalog] = useState({});
    const [pendingItemProvision, setPendingItemProvision] = useState([]);
    const baselineCatalogRef = useRef({
        techniqueIds: [],
        itemIds: [],
        trackIds: [],
        worldCharIds: [],
    });
    /** Lore section keys this editor loaded or last wrote. Not every world.json key. */
    const loadedLoreSectionKeysRef = useRef([]);
    const configJsonModeRef = useRef(false);
    const loreSectionsJsonModeRef = useRef(false);
    const schemaJsonModeRef = useRef(false);

    useEffect(() => {
        mechanicsRef.current = mechanics;
    }, [mechanics]);

    useEffect(() => {
        loreRef.current = lore;
    }, [lore]);

    useEffect(() => {
        if (!focusTechniquesToken) return;
        techniquesRef.current?.scrollIntoView({ behavior: 'smooth', block: 'start' });
    }, [focusTechniquesToken, worldId, mechanics]);

    useEffect(() => {
        if (!focusTracksToken) return;
        tracksSectionRef.current?.scrollIntoView({ behavior: 'smooth', block: 'start' });
    }, [focusTracksToken, worldId]);

    const load = useCallback(async () => {
        if (!worldId || isNewWorld) {
            loadedLoreSectionKeysRef.current = [];
            setLoadFailed(false);
            setWorldLoadError('');
            return;
        }
        try {
        const r = await fetch(`${base}/api/studio/world/${encodeURIComponent(worldId)}`);
        const d = await r.json().catch(() => ({}));
        if (!r.ok) {
            const msg = (typeof d.detail === 'string' && d.detail) || 'Could not load this world';
            setLoadFailed(true);
            setWorldLoadError(msg);
            notify?.(msg, 'error');
            return;
        }
        setLoadFailed(false);
        setWorldLoadError('');
        setDisplayName(d.config?.world_name || worldId);
        setMechanics(d.config?.mechanics === true);
        setLore(true);
        setSchemaRows(Array.isArray(d.config?.character_schema) ? d.config.character_schema : []);
        hadSchemaRef.current = Boolean(d.config?.character_schema?.length);
        setTechniques(d.techniques && typeof d.techniques === 'object' ? d.techniques : {});
        setSeed(worldSeedFromRules(d.world_rules));
        setTracks(Array.isArray(d.tracks) ? d.tracks : []);
        setCoverImage(d.cover_image || '');
        setIntroMessage(typeof d.world_rules?.intro_message === 'string' ? d.world_rules.intro_message : '');
        setWorldCharIds(Array.isArray(d.characters) ? d.characters : []);
        setTechniqueIds(d.technique_ids || []);
        setItems(d.items && typeof d.items === 'object' ? d.items : {});
        setItemIds(d.item_ids || []);
        setTrackIds(d.track_ids || []);
        lastTechCount.current = (d.technique_ids || []).length;
        lastTrackCount.current = (d.track_ids || []).length;
        setSimulation(simulationFromConfig(d.config));
        const loadedSections = loreSectionsFromWorldRules(d.world_rules);
        setLoreSections(loadedSections);
        loadedLoreSectionKeysRef.current = loadedLoreSectionKeys(loadedSections);
        setLocationRows(normalizeLocationFormRows(d.locations || []));
        setSecretRows(normalizeSecretFormRows(d.secrets));
        setFactionRows(normalizeFactionRows(d.factions));
        setStorylineRows(normalizeStorylineRows(d.storylines));
        setScenarioRows(Array.isArray(d.starting_scenarios) ? d.starting_scenarios.map((row, i) => ({
            ...row,
            first_message: String(row?.first_message || row?.scenario || row?.opening || '').trim(),
            context: Object.prototype.hasOwnProperty.call(row || {}, 'context')
                ? String(row?.context || '').trim()
                : String(row?.scenario || row?.scene || '').trim(),
            location: String(row?.location || '').trim(),
            characters: normalizeScenarioCharacters(row?.characters),
            _clientId: row?._clientId || `scenario-loaded-${i}`,
        })) : []);
        setHardRuleRows(Array.isArray(d.hard_rules) ? d.hard_rules.map((row, i) => ({
            _clientId: row?._clientId || row?.id || `hard-rule-loaded-${i}`,
            id: String(row?.id || '').trim(),
            text: String(row?.text || row?.rule_text || '').trim(),
        })) : []);
        setWorldLoreData(d.world_lore && typeof d.world_lore === 'object' ? d.world_lore : {});
        setTechniquePatches(d.technique_patches && typeof d.technique_patches === 'object' ? d.technique_patches : {});
        setItemPatches(d.item_patches && typeof d.item_patches === 'object' ? d.item_patches : {});
        setPendingTechniqueCatalog({});
        setPendingTechniqueProvision([]);
        setPendingItemCatalog({});
        setPendingItemProvision([]);
        baselineCatalogRef.current = {
            techniqueIds: [...(d.technique_ids || [])],
            itemIds: [...(d.item_ids || [])],
            trackIds: [...(d.track_ids || [])],
            worldCharIds: [...(Array.isArray(d.characters) ? d.characters : [])],
        };
        onDirtyChange?.(false);
        } catch {
            const msg = 'Could not load this world';
            setLoadFailed(true);
            setWorldLoadError(msg);
            notify?.(msg, 'error');
        }
    }, [base, worldId, isNewWorld, onDirtyChange, notify]);

    /** Refresh linked techniques/items only — never reload lore, simulation, or other unsaved form state. */
    const reloadCatalogFromServer = useCallback(async () => {
        if (!worldId) return;
        const r = await fetch(`${base}/api/studio/world/${encodeURIComponent(worldId)}`);
        if (!r.ok) return;
        const d = await r.json();
        setTechniques(d.techniques && typeof d.techniques === 'object' ? d.techniques : {});
        setTechniqueIds(Array.isArray(d.technique_ids) ? d.technique_ids : []);
        setTechniquePatches(d.technique_patches && typeof d.technique_patches === 'object' ? d.technique_patches : {});
        setItems(d.items && typeof d.items === 'object' ? d.items : {});
        setItemIds(Array.isArray(d.item_ids) ? d.item_ids : []);
        setItemPatches(d.item_patches && typeof d.item_patches === 'object' ? d.item_patches : {});
        if (typeof d.config?.mechanics === 'boolean') {
            setMechanics(d.config.mechanics);
            mechanicsRef.current = d.config.mechanics;
        }
    }, [base, worldId]);

    const runLint = useCallback(async (silent = false) => {
        if (!worldId) return null;
        setLintBusy(true);
        try {
            const r = await fetch(`${base}/api/studio/world/${encodeURIComponent(worldId)}/lint`);
            if (!r.ok) {
                if (!silent) notify?.(await r.text() || 'Lint failed', 'error');
                return null;
            }
            const data = await r.json();
            setLintIssues(Array.isArray(data.issues) ? data.issues : []);
            if (!silent && data.error_count > 0) {
                notify?.(`${data.error_count} integrity issue(s) found`, 'warning');
            }
            return data;
        } catch (e) {
            if (!silent) notify?.(String(e), 'error');
            return null;
        } finally {
            setLintBusy(false);
        }
    }, [base, worldId, notify]);

    const lintIssuesForChar = useCallback(
        (charId) => (lintIssues || []).filter((i) => i.char_id === charId),
        [lintIssues],
    );

    const fixLintIssue = useCallback(async (issue) => {
        await runLintFix(
            { apiBase: base, worldId, issue, notify },
            async () => {
                await reloadCatalogFromServer();
                await runLint(true);
            },
        );
    }, [base, worldId, notify, reloadCatalogFromServer, runLint]);

    const handleExportWorld = async () => {
        if (!worldId || exportBusy) return;
        setExportBusy(true);
        try {
            const res = await fetch(`${base}/api/studio/world/${encodeURIComponent(worldId)}/export`);
            if (!res.ok) {
                const body = await res.json().catch(() => ({}));
                notify?.(body.detail || 'Export failed', 'error');
                return;
            }
            const blob = await res.blob();
            const dispo = res.headers.get('Content-Disposition') || '';
            const match = dispo.match(/filename="?([^";]+)"?/i);
            const filename = match?.[1] || `${worldId}.etw`;
            const url = URL.createObjectURL(blob);
            const a = document.createElement('a');
            a.href = url;
            a.download = filename;
            a.click();
            URL.revokeObjectURL(url);
            notify?.('World exported', 'success');
        } catch (e) {
            notify?.(String(e), 'error');
        } finally {
            setExportBusy(false);
        }
    };

    const handleImportWorldFile = async (file) => {
        if (!file || importBusy) return;
        setImportBusy(true);
        try {
            const fd = new FormData();
            fd.append('file', file);
            const res = await fetch(`${base}/api/studio/world/import`, {
                method: 'POST',
                body: fd,
            });
            const txt = await res.text();
            let data = {};
            try {
                data = JSON.parse(txt);
            } catch {
                data = {};
            }
            if (!res.ok) {
                notify?.(data?.detail || txt || 'Import failed', 'error');
                return;
            }
            notify?.(worldImportNotice(data), 'success');
            onWorldCreated?.(data.world_id);
        } catch (e) {
            notify?.(String(e), 'error');
        } finally {
            setImportBusy(false);
            if (importFileRef.current) importFileRef.current.value = '';
        }
    };

    const applyConfigDraft = useCallback((parsed) => {
        const err = validateConfigImport(parsed);
        if (err) return err;
        if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed) || !Object.keys(parsed).length) {
            return null;
        }

        const nextSim = simulationFromConfig(parsed);
        const nextMech = typeof parsed.mechanics === 'boolean' ? parsed.mechanics : mechanics;
        const nextLore = typeof parsed.lore === 'boolean' ? parsed.lore : lore;
        const nextSchema = parsed.character_schema
            ? normalizeCharacterSchemaRows(parsed.character_schema)
            : schemaRows;
        const nextName = parsed.world_name ? String(parsed.world_name) : displayName;

        setSimulation(nextSim);
        if (parsed.world_name) setDisplayName(nextName);
        setMechanics(nextMech);
        setLore(nextLore);
        mechanicsRef.current = nextMech;
        loreRef.current = nextLore;
        if (parsed.character_schema) setSchemaRows(nextSchema);
        if (parsed.hard_rules != null) {
            try {
                setHardRuleRows(normalizeHardRuleFormRows(parsed.hard_rules));
            } catch {
                /* ignore malformed hard_rules on config paste */
            }
        }
        onDirtyChange?.(true);
        return null;
    }, [mechanics, lore, schemaRows, displayName, onDirtyChange]);

    const applyLoreDraft = useCallback((parsed, { syncForm = true } = {}) => {
        const err = validateLoreImport(parsed);
        if (err) return err;
        if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed) || !Object.keys(parsed).length) {
            return null;
        }

        const rows = loreSectionsFromJson(parsed);
        if (syncForm) {
            if (typeof parsed.intro_message === 'string') setIntroMessage(parsed.intro_message);
            if (rows.length) setLoreSections(rows);
        }
        if (rows.length && !lore) {
            setLore(true);
            loreRef.current = true;
        }
        onDirtyChange?.(true);
        return null;
    }, [lore, onDirtyChange]);

    const registerLinkedTechnique = useCallback((created) => {
        if (!created?.id) return;
        setTechniqueIds((ids) => (ids.includes(created.id) ? ids : [...ids, created.id]));
        setTechniques((prev) => ({ ...prev, [created.id]: created }));
    }, []);

    const registerLinkedItem = useCallback((created) => {
        if (!created?.id) return;
        setItemIds((ids) => (ids.includes(created.id) ? ids : [...ids, created.id]));
        setItems((prev) => ({ ...prev, [created.id]: created }));
    }, []);

    const stageTechniqueIds = useCallback((ids) => {
        const unique = [...new Set((ids || []).map((id) => String(id || '').trim()).filter(Boolean))];
        if (!unique.length) return;
        setTechniqueIds((current) => [...new Set([...current, ...unique])]);
        setTechniques((prev) => {
            const next = { ...prev };
            for (const id of unique) {
                if (!next[id]) next[id] = { id, name: id };
            }
            return next;
        });
    }, []);

    const stageItemIds = useCallback((ids) => {
        const unique = [...new Set((ids || []).map((id) => String(id || '').trim()).filter(Boolean))];
        if (!unique.length) return;
        setItemIds((current) => [...new Set([...current, ...unique])]);
        setItems((prev) => {
            const next = { ...prev };
            for (const id of unique) {
                if (!next[id]) next[id] = { id, name: id };
            }
            return next;
        });
    }, []);

    const applyTechniqueJsonDraft = useCallback((parsed) => {
        const next = resolveTechniqueJsonDraft({
            techniquePatches,
            pendingTechniqueCatalog,
            pendingTechniqueProvision,
            techniqueIds,
            enableMechanics: mechanicsRef.current,
        }, parsed);
        setTechniquePatches(next.techniquePatches);
        setPendingTechniqueCatalog(next.pendingTechniqueCatalog);
        setPendingTechniqueProvision(next.pendingTechniqueProvision);
        stageTechniqueIds(next.techniqueIds.filter((id) => !techniqueIds.includes(id)));
        if (next.enableMechanics && !mechanicsRef.current) {
            setMechanics(true);
            mechanicsRef.current = true;
        }
        onDirtyChange?.(true);
    }, [
        techniquePatches, pendingTechniqueCatalog, pendingTechniqueProvision, techniqueIds,
        onDirtyChange, stageTechniqueIds,
    ]);

    const applyItemJsonDraft = useCallback((parsed) => {
        const next = resolveItemJsonDraft({
            itemPatches,
            pendingItemCatalog,
            pendingItemProvision,
            itemIds,
            enableMechanics: mechanicsRef.current,
        }, parsed);
        setItemPatches(next.itemPatches);
        setPendingItemCatalog(next.pendingItemCatalog);
        setPendingItemProvision(next.pendingItemProvision);
        stageItemIds(next.itemIds.filter((id) => !itemIds.includes(id)));
        if (next.enableMechanics && !mechanicsRef.current) {
            setMechanics(true);
            mechanicsRef.current = true;
        }
        onDirtyChange?.(true);
    }, [
        itemPatches, pendingItemCatalog, pendingItemProvision, itemIds,
        onDirtyChange, stageItemIds,
    ]);

    const persistWorldForm = useCallback(async ({ silent = true, draft = {}, targetWorldId = null } = {}) => {
        const wid = String(targetWorldId || worldId || '').trim();
        if (!wid) return false;
        if (loadFailed && !isNewWorld) {
            notify?.('This world could not be loaded. Save is blocked.', 'error');
            return false;
        }

        const activeMechanics = draft.enableMechanics ?? mechanics;
        const activeLore = true;
        const activeTechniquePatches = draft.techniquePatches ?? techniquePatches;
        const activeItemPatches = draft.itemPatches ?? itemPatches;
        const activePendingTechniqueCatalog = draft.pendingTechniqueCatalog ?? pendingTechniqueCatalog;
        const activePendingTechniqueProvision = draft.pendingTechniqueProvision ?? pendingTechniqueProvision;
        const activePendingItemCatalog = draft.pendingItemCatalog ?? pendingItemCatalog;
        const activePendingItemProvision = draft.pendingItemProvision ?? pendingItemProvision;
        const activeTechniqueIds = draft.techniqueIds ?? techniqueIds;
        const activeItemIds = draft.itemIds ?? itemIds;
        const activeTrackIds = draft.trackIds ?? trackIds;
        const activeWorldCharIds = draft.worldCharIds ?? worldCharIds;
        const activePendingCharacters = draft.pendingCharacterProvision ?? pendingCharacterProvision;
        const activeWorldLoreData = draft.worldLoreData ?? worldLoreData;
        const activeLoreSections = draft.loreSections ?? loreSections;
        const activeIntroMessage = draft.introMessage ?? introMessage;

        const configRes = await fetch(`${base}/api/studio/world/config`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ world_id: wid, mechanics: activeMechanics, lore: activeLore }),
        });
        if (!configRes.ok) {
            if (!silent) notify?.(await configRes.text() || 'Could not save world config', 'error');
            return false;
        }

        const patch = configPatchFromSimulation(simulation);
        const settingsRes = await fetch(`${base}/api/studio/world/settings`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
                world_id: wid,
                world_name: displayName || undefined,
                ...patch,
            }),
        });
        if (!settingsRes.ok) {
            if (!silent) notify?.(await settingsRes.text() || 'Could not save world settings', 'error');
            return false;
        }
        const loreSectionsPayload = loreSectionsForSave(
            activeLoreSections,
            loadedLoreSectionKeysRef.current,
        );
        const loreRes = await fetch(`${base}/api/studio/world/save`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
                world_id: wid,
                lore_sections: loreSectionsPayload,
                name: displayName || undefined,
                intro_message: activeIntroMessage,
            }),
        });
        if (!loreRes.ok) {
            if (!silent) notify?.(await loreRes.text() || 'Could not save lore', 'error');
            return false;
        }
        loadedLoreSectionKeysRef.current = loadedLoreSectionKeys(loreSectionsPayload);
        const locRes = await fetch(`${base}/api/studio/world/locations`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
                world_id: wid,
                locations: serializeLocationsForSave(locationRows),
            }),
        });
        if (!locRes.ok) {
            if (!silent) notify?.(await locRes.text() || 'Could not save locations', 'error');
            return false;
        }
        const secretRes = await fetch(`${base}/api/studio/world/secrets`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
                world_id: wid,
                secrets: serializeSecretsForSave(secretRows),
            }),
        });
        if (!secretRes.ok) {
            if (!silent) notify?.(await secretRes.text() || 'Could not save secrets', 'error');
            return false;
        }
        const factionRes = await fetch(`${base}/api/studio/world/factions`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
                world_id: wid,
                factions: serializeFactionsForSave(factionRows),
            }),
        });
        if (!factionRes.ok) {
            if (!silent) notify?.(await factionRes.text() || 'Could not save factions', 'error');
            return false;
        }
        const storylineRes = await fetch(`${base}/api/studio/world/storylines`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
                world_id: wid,
                storylines: serializeStorylinesForSave(storylineRows),
            }),
        });
        if (!storylineRes.ok) {
            if (!silent) notify?.(await storylineRes.text() || 'Could not save storylines', 'error');
            return false;
        }
        const scenarioRes = await fetch(`${base}/api/studio/world/scenarios`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
                world_id: wid,
                scenarios: sanitizeStartingScenariosForSave(scenarioRows),
            }),
        });
        if (!scenarioRes.ok) {
            if (!silent) notify?.(await scenarioRes.text() || 'Could not save scenarios', 'error');
            return false;
        }
        const hardRulesRes = await fetch(`${base}/api/studio/world/hard-rules`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
                world_id: wid,
                hard_rules: hardRuleRows
                    .filter((row) => String(row.text || '').trim())
                    .map((row) => {
                        const text = String(row.text || '').trim();
                        const id = String(row.id || '').trim();
                        return id ? { id, text } : { text };
                    }),
            }),
        });
        if (!hardRulesRes.ok) {
            if (!silent) notify?.(await hardRulesRes.text() || 'Could not save hard rules', 'error');
            return false;
        }
        if (hadSchemaRef.current || schemaRows.some((r) => String(r.name || '').trim())) {
            const schemaRes = await fetch(`${base}/api/studio/world/schema`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({
                    world_id: wid,
                    character_schema: schemaRows.filter((r) => r.name?.trim()),
                }),
            });
            if (!schemaRes.ok) {
                if (!silent) notify?.(await schemaRes.text() || 'Could not save character schema', 'error');
                return false;
            }
            hadSchemaRef.current = schemaRows.some((r) => String(r.name || '').trim());
        }

        let provisionPartial = false;
        let techniqueProvisionNext = null;
        let itemProvisionNext = null;

        if (Object.keys(activePendingTechniqueCatalog).length) {
            try {
                const importData = await postLibraryImport(base, 'techniques', activePendingTechniqueCatalog);
                const ids = Object.keys(activePendingTechniqueCatalog);
                await postBulkLink(base, 'techniques', wid, ids);
                if (!silent && importData) {
                    notify?.(`Techniques: ${importSummary(importData)}`, 'success');
                }
            } catch (e) {
                if (!silent) notify?.(String(e?.message || e), 'error');
                return false;
            }
        }
        if (activePendingTechniqueProvision.length) {
            const techRows = activePendingTechniqueProvision.map(normalizeTechniqueSuggestion).filter(Boolean);
            if (techRows.length) {
                const res = await fetch(`${base}/api/studio/provision_assets`, {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({
                        world_id: wid,
                        techniques: techRows,
                        items: [],
                        enrich: false,
                    }),
                });
                let data = {};
                try {
                    data = await res.json();
                } catch {
                    data = {};
                }
                if (!res.ok) {
                    if (!silent) notify?.(data.error || data.detail || 'Technique provision failed', 'error');
                    return false;
                }
                for (const created of data.created_techniques || []) {
                    registerLinkedTechnique(created);
                }
                if (Array.isArray(data.errors) && data.errors.length) {
                    provisionPartial = true;
                    techniqueProvisionNext = pendingRowsAfterProvision(
                        activePendingTechniqueProvision,
                        data.created_techniques || [],
                    );
                    setPendingTechniqueProvision(techniqueProvisionNext);
                    notify?.(
                        provisionErrorMessage(data.errors, 'Some techniques could not be created'),
                        'warning',
                    );
                }
            }
        }
        if (Object.keys(activePendingItemCatalog).length) {
            try {
                const importData = await postLibraryImport(base, 'items', activePendingItemCatalog);
                const ids = Object.keys(activePendingItemCatalog);
                await postBulkLink(base, 'items', wid, ids);
                if (!silent && importData) {
                    notify?.(`Items: ${importSummary(importData)}`, 'success');
                }
            } catch (e) {
                if (!silent) notify?.(String(e?.message || e), 'error');
                return false;
            }
        }
        if (activePendingItemProvision.length) {
            const itemRows = activePendingItemProvision.map(normalizeItemSuggestion).filter(Boolean);
            if (itemRows.length) {
                const res = await fetch(`${base}/api/studio/provision_assets`, {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({
                        world_id: wid,
                        techniques: [],
                        items: itemRows,
                        enrich: false,
                    }),
                });
                let data = {};
                try {
                    data = await res.json();
                } catch {
                    data = {};
                }
                if (!res.ok) {
                    if (!silent) notify?.(data.error || data.detail || 'Item provision failed', 'error');
                    return false;
                }
                for (const created of data.created_items || []) {
                    registerLinkedItem(created);
                }
                if (Array.isArray(data.errors) && data.errors.length) {
                    provisionPartial = true;
                    itemProvisionNext = pendingRowsAfterProvision(
                        activePendingItemProvision,
                        data.created_items || [],
                    );
                    setPendingItemProvision(itemProvisionNext);
                    notify?.(
                        provisionErrorMessage(data.errors, 'Some items could not be created'),
                        'warning',
                    );
                }
            }
        }

        if (Object.keys(activeTechniquePatches).length) {
            const techPatchRes = await fetch(`${base}/api/studio/world/technique-patches`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ world_id: wid, patches: activeTechniquePatches }),
            });
            if (!techPatchRes.ok) {
                if (!silent) notify?.(await techPatchRes.text() || 'Could not save technique patches', 'error');
                return false;
            }
        }
        if (Object.keys(activeItemPatches).length) {
            const itemPatchRes = await fetch(`${base}/api/studio/world/item-patches`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ world_id: wid, patches: activeItemPatches }),
            });
            if (!itemPatchRes.ok) {
                if (!silent) notify?.(await itemPatchRes.text() || 'Could not save item patches', 'error');
                return false;
            }
        }

        if (activeWorldLoreData && typeof activeWorldLoreData === 'object') {
            try {
                await postWorldJsonLayer(base, 'world_lore', wid, activeWorldLoreData);
            } catch (e) {
                if (!silent) notify?.(String(e?.message || e), 'error');
                return false;
            }
        }
        const baseline = baselineCatalogRef.current;
        for (const tid of baseline.techniqueIds) {
            if (!activeTechniqueIds.includes(tid)) {
                const res = await fetch(`${base}/api/library/techniques/${encodeURIComponent(tid)}/unlink`, {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ world_id: wid }),
                });
                if (!res.ok) {
                    if (!silent) notify?.(await res.text() || `Could not unlink technique ${tid}`, 'error');
                    return false;
                }
            }
        }
        const techToLink = activeTechniqueIds.filter((id) => !baseline.techniqueIds.includes(id));
        if (techToLink.length) {
            try {
                await postBulkLink(base, 'techniques', wid, techToLink);
            } catch (e) {
                if (!silent) notify?.(String(e?.message || e), 'error');
                return false;
            }
        }

        for (const iid of baseline.itemIds) {
            if (!activeItemIds.includes(iid)) {
                const res = await fetch(`${base}/api/library/items/${encodeURIComponent(iid)}/unlink`, {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ world_id: wid }),
                });
                if (!res.ok) {
                    if (!silent) notify?.(await res.text() || `Could not unlink item ${iid}`, 'error');
                    return false;
                }
            }
        }
        const itemsToLink = activeItemIds.filter((id) => !baseline.itemIds.includes(id));
        if (itemsToLink.length) {
            try {
                await postBulkLink(base, 'items', wid, itemsToLink);
            } catch (e) {
                if (!silent) notify?.(String(e?.message || e), 'error');
                return false;
            }
        }

        for (const tid of baseline.trackIds) {
            if (!activeTrackIds.includes(tid)) {
                const res = await fetch(`${base}/api/library/tracks/${encodeURIComponent(tid)}/unlink`, {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ world_id: wid }),
                });
                if (!res.ok) {
                    if (!silent) notify?.(await res.text() || `Could not unlink track ${tid}`, 'error');
                    return false;
                }
            }
        }
        const tracksToLink = activeTrackIds.filter((id) => !baseline.trackIds.includes(id));
        for (const tid of tracksToLink) {
            const res = await fetch(`${base}/api/library/tracks/${encodeURIComponent(tid)}/link`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ world_id: wid }),
            });
            if (!res.ok) {
                if (!silent) notify?.(await res.text() || `Could not link track ${tid}`, 'error');
                return false;
            }
        }

        const castIds = [...activeWorldCharIds];
        for (const row of activePendingCharacters) {
            const key = nameId(row?.name, { word: 'character' });
            if (!String(row?.name || '').trim()) continue;
            // Saved by an earlier attempt that failed further on: update that card.
            const savedKey = provisionedCharKeysRef.current.get(row);
            const saved = await saveCharacterRecord({
                apiBase: base,
                worldId: 'standalone',
                charKey: savedKey || key,
                create: !savedKey,
                character: {
                    type: 'character',
                    name: row.name,
                    appearance: row.appearance || '',
                    personality: row.personality || '',
                    speech_style: row.speaking_style || '',
                    pronouns: row.pronouns || '',
                    background: row.background || '',
                },
            });
            if (!saved.ok) {
                if (!silent) notify?.(saved.errorText || `Could not save character ${row.name}`, 'error');
                return false;
            }
            const finalKey = savedKey || saved.charKey;
            provisionedCharKeysRef.current.set(row, finalKey);
            if (!castIds.includes(finalKey)) castIds.push(finalKey);
        }

        for (const cid of baseline.worldCharIds) {
            if (!castIds.includes(cid)) {
                const res = await fetch(`${base}/api/studio/character/unlink`, {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ world_id: wid, char_key: cid }),
                });
                if (!res.ok) {
                    if (!silent) notify?.(await res.text() || `Could not unlink character ${cid}`, 'error');
                    return false;
                }
            }
        }
        for (const cid of castIds) {
            if (!baseline.worldCharIds.includes(cid)) {
                const linked = await linkCharacter({ apiBase: base, worldId: wid, charKey: cid });
                if (!linked.ok) {
                    if (!silent) notify?.(linked.errorText || `Could not link character ${cid}`, 'error');
                    return false;
                }
            }
        }

        baselineCatalogRef.current = {
            techniqueIds: [...activeTechniqueIds],
            itemIds: [...activeItemIds],
            trackIds: [...activeTrackIds],
            worldCharIds: [...castIds],
        };
        setWorldCharIds(castIds);
        setTechniquePatches(activeTechniquePatches);
        setItemPatches(activeItemPatches);
        setPendingTechniqueCatalog({});
        setPendingTechniqueProvision(techniqueProvisionNext ?? []);
        setPendingItemCatalog({});
        setPendingItemProvision(itemProvisionNext ?? []);
        setPendingCharacterProvision([]);
        if (draft.enableMechanics) {
            setMechanics(true);
            mechanicsRef.current = true;
        }
        if (provisionPartial) {
            onDirtyChange?.(true);
            await reloadCatalogFromServer();
            await runLint(true);
            onSchemaSaved?.();
            return false;
        }
        onDirtyChange?.(false);
        if (!silent) {
            const pendingCount = pendingArchitectSections.length
                + schemaSuggest.length
                + techniqueSuggest.length
                + itemSuggest.length
                + locationSuggest.length
                + characterSuggest.length;
            if (pendingCount > 0) {
                notify?.(
                    `World saved. ${pendingCount} suggestion(s) still pending.`,
                    'info',
                );
            } else {
                notify?.('World saved', 'success');
            }
        }
        await reloadCatalogFromServer();
        await runLint(true);
        onSchemaSaved?.();
        return true;
    }, [
        base, worldId, isNewWorld, loadFailed, mechanics, lore, simulation, displayName, loreSections, introMessage,
        locationRows, secretRows, factionRows, storylineRows, scenarioRows, hardRuleRows, schemaRows, techniquePatches, itemPatches, worldLoreData,
        techniqueIds, itemIds, trackIds, worldCharIds, pendingTechniqueCatalog, pendingTechniqueProvision,
        pendingItemCatalog, pendingItemProvision, pendingCharacterProvision, onDirtyChange, notify, runLint, pendingArchitectSections,
        schemaSuggest, techniqueSuggest, itemSuggest, locationSuggest, characterSuggest, reloadCatalogFromServer, onSchemaSaved,
        registerLinkedTechnique, registerLinkedItem,
    ]);

    const saveWorld = async () => {
        if (!worldId || isNewWorld) return;
        setSaveState('saving');
        let draft = {};
        try {
            if (jsonMode && jsonText.trim()) {
                const parsed = JSON.parse(jsonText);
                const err = applyLoreDraft(parsed, { syncForm: false });
                if (err) throw new Error(err);
                draft.introMessage = typeof parsed.intro_message === 'string' ? parsed.intro_message : introMessage;
                draft.loreSections = loreSectionsFromJson(parsed).length
                    ? loreSectionsFromJson(parsed)
                    : loreSections;
                if (loreSectionsFromJson(parsed).length && !lore) draft.lore = true;
            }
            const techState = {
                techniquePatches: draft.techniquePatches ?? techniquePatches,
                pendingTechniqueCatalog: draft.pendingTechniqueCatalog ?? pendingTechniqueCatalog,
                pendingTechniqueProvision: draft.pendingTechniqueProvision ?? pendingTechniqueProvision,
                techniqueIds: draft.techniqueIds ?? techniqueIds,
                enableMechanics: draft.enableMechanics ?? mechanicsRef.current,
            };
            if (techJsonMode && techJsonText.trim()) {
                const techDraft = resolveTechniqueJsonDraft(techState, JSON.parse(techJsonText));
                draft = { ...draft, ...techDraft };
            }
            const itemState = {
                itemPatches: draft.itemPatches ?? itemPatches,
                pendingItemCatalog: draft.pendingItemCatalog ?? pendingItemCatalog,
                pendingItemProvision: draft.pendingItemProvision ?? pendingItemProvision,
                itemIds: draft.itemIds ?? itemIds,
                enableMechanics: draft.enableMechanics ?? mechanicsRef.current,
            };
            if (itemJsonMode && itemJsonText.trim()) {
                const itemDraft = resolveItemJsonDraft(itemState, JSON.parse(itemJsonText));
                draft = { ...draft, ...itemDraft };
            }
        } catch (e) {
            notify?.(e?.message || String(e), 'error');
            setSaveState('');
            return;
        }

        const missing = [];
        if (!inWorldChars.length) missing.push('cast (at least one character)');
        if (missing.length) {
            const okIncomplete = await modalConfirm({
                title: 'World not ready to play',
                message: `Missing: ${missing.join('; ')}. Save anyway?`,
                confirmText: 'Save anyway',
                cancelText: 'Cancel',
            });
            if (!okIncomplete) {
                setSaveState('');
                return;
            }
        }

        const ok = await persistWorldForm({ silent: false, draft });
        if (ok) {
            if (draft.loreSections) setLoreSections(draft.loreSections);
            if (draft.introMessage != null) setIntroMessage(draft.introMessage);
            if (draft.worldLoreData) setWorldLoreData(draft.worldLoreData);
            if (draft.techniqueIds) {
                setTechniqueIds(draft.techniqueIds);
                stageTechniqueIds(draft.techniqueIds);
            }
            if (draft.itemIds) {
                setItemIds(draft.itemIds);
                stageItemIds(draft.itemIds);
            }
        }
        setSaveState(ok ? 'ok' : '');
        if (ok) setTimeout(() => setSaveState(''), 2000);
    };

    useEffect(() => {
        load();
    }, [load]);

    useEffect(() => {
        if (worldId && !isNewWorld) {
            void runLint(true);
        } else {
            setLintIssues([]);
        }
    }, [worldId, isNewWorld, runLint]);

    useEffect(() => {
        if (techniqueIds.length > lastTechCount.current && techScrollRef.current) {
            techScrollRef.current.scrollTo({ top: techScrollRef.current.scrollHeight, behavior: 'smooth' });
        }
        lastTechCount.current = techniqueIds.length;
    }, [techniqueIds.length]);

    useEffect(() => {
        if (trackIds.length > lastTrackCount.current && trackScrollRef.current) {
            trackScrollRef.current.scrollTo({ top: trackScrollRef.current.scrollHeight, behavior: 'smooth' });
        }
        lastTrackCount.current = trackIds.length;
    }, [trackIds.length]);

    const handleLinkCharacter = (charId) => {
        const cid = String(charId || '').trim();
        if (!cid || !worldId || worldCharIds.includes(cid)) return;
        setWorldCharIds((ids) => [...ids, cid]);
        onDirtyChange?.(true);
    };

    const handleUnlinkCharacter = (cid) => {
        if (!confirm('Unlink from this world?')) return;
        setWorldCharIds((ids) => ids.filter((id) => id !== cid));
        onDirtyChange?.(true);
    };


    const fillFormFromAnalystResponse = (d) => {
        const sections = loreSectionsFromAnalyst(d);
        const draft = worldDraftFromAnalyst(d);
        const filled = [];

        if (draft && worldDraftHasContent(draft)) {
            setSimulation((sim) => applyWorldDraftToSimulation(sim, draft));
            if (draft.intro_message) setIntroMessage(draft.intro_message);
            const suggestedName = String(draft.suggested_world_name || '').trim();
            if (suggestedName) {
                // Never override a name the user already typed (or a loaded world name).
                setDisplayName((prev) => (String(prev || '').trim() ? prev : suggestedName));
                if (isNewWorld) {
                    setWorldSlugDraft((prev) => (
                        String(prev || '').trim() ? prev : idForWorld(suggestedName)
                    ));
                }
            }
            const nextMech = draft.mechanics !== undefined ? !!draft.mechanics : mechanics;
            const nextLore = draft.lore !== undefined ? !!draft.lore : lore;
            if (draft.mechanics !== undefined) setMechanics(nextMech);
            if (draft.lore !== undefined) setLore(nextLore);
            if (sections.length && !nextLore) {
                setLore(true);
                loreRef.current = true;
            }
            setPendingWorldDraft(draft);
            filled.push('simulation settings');
        }
        if (sections.length) {
            setPendingArchitectSections(sections);
            filled.push(`${sections.length} lore section suggestion(s)`);
        }
        if (Array.isArray(d.suggested_schema_fields) && d.suggested_schema_fields.length) {
            setSchemaSuggest(d.suggested_schema_fields);
            filled.push(`${d.suggested_schema_fields.length} schema field suggestion(s)`);
        }
        if (Array.isArray(d.suggested_techniques) && d.suggested_techniques.length) {
            const rows = d.suggested_techniques.map(normalizeTechniqueSuggestion).filter(Boolean);
            setTechniqueSuggest(rows);
            if (rows.length) filled.push(`${rows.length} technique suggestion(s)`);
        }
        if (Array.isArray(d.suggested_items) && d.suggested_items.length) {
            const rows = d.suggested_items.map(normalizeItemSuggestion).filter(Boolean);
            setItemSuggest(rows);
            if (rows.length) filled.push(`${rows.length} item suggestion(s)`);
        }
        if (Array.isArray(d.suggested_locations) && d.suggested_locations.length) {
            const rows = d.suggested_locations.map(normalizeLocationSuggestion).filter(Boolean);
            setLocationSuggest(rows);
            if (rows.length) filled.push(`${rows.length} location suggestion(s)`);
        }
        if (Array.isArray(d.suggested_characters) && d.suggested_characters.length) {
            const rows = d.suggested_characters.map(normalizeCharacterSuggestion).filter(Boolean);
            setCharacterSuggest(rows);
            if (rows.length) filled.push(`${rows.length} character suggestion(s)`);
        }
        if (filled.length) onDirtyChange?.(true);
        return filled;
    };

    const runArchitect = async (seedOverride) => {
        setArchitectErr('');
        setArchitectStatus('Starting Architect…');
        setArchitectBusy(true);
        try {
            const payload = { seed: typeof seedOverride === 'string' ? seedOverride : seed };
            if (worldId) payload.world_id = worldId;
            const res = await fetch(`${base}/api/studio/analyst/world/stream`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify(payload),
            });
            if (!res.ok) {
                setArchitectErr(await res.text());
                return;
            }
            if (!res.body?.getReader) {
                setArchitectErr('Streaming not supported in this browser.');
                return;
            }
            const { consumeArchitectStream } = await import('./utils/architectStream');
            let d = null;
            let streamError = '';
            await consumeArchitectStream(res.body.getReader(), {
                onProgress: (event) => {
                    const msg = String(event?.message || '').trim();
                    if (msg) setArchitectStatus(msg);
                },
                onError: (message) => {
                    streamError = message;
                },
                onDone: (result) => {
                    d = result;
                },
            });
            if (streamError) {
                setArchitectErr(streamError);
                return;
            }
            if (!d) {
                setArchitectErr('Architect returned no result.');
                return;
            }
            if (d?.seed_error) {
                const msg = String(d.seed_error);
                setArchitectErr(msg);
                notify?.(msg, 'warning');
                return;
            }
            const filled = fillFormFromAnalystResponse(d);
            if (!filled.length) {
                notify?.('No extractable content generated. Try a longer seed or check your API key.', 'warning');
            } else if (isNewWorld || !worldId) {
                notify?.(
                    `Generated ${filled.join(', ')}. Review suggestions, set a world id if needed, then create the world.`,
                    'success',
                );
            } else {
                notify?.(
                    `Generated ${filled.join(', ')}. Review suggestions, then click Save World when ready.`,
                    'success',
                );
            }
        } catch (e) {
            const raw = String(e?.message || e || '');
            const timedOut = /failed to fetch|networkerror|aborted|timeout/i.test(raw);
            setArchitectErr(
                timedOut
                    ? 'Architect timed out while crawling or extracting. Keep this tab open and try again; a wiki seed can take several minutes.'
                    : raw,
            );
        } finally {
            setArchitectBusy(false);
            setArchitectStatus('');
        }
    };

    const ensureMechanicsEnabled = () => {
        if (mechanicsRef.current) return;
        setMechanics(true);
        mechanicsRef.current = true;
        onDirtyChange?.(true);
    };

    const acceptArchitectSection = (section) => {
        setLoreSections((rows) => mergeLoreSectionRows(rows, [section]));
        setPendingArchitectSections((rows) => rows.filter((s) => s.key !== section.key || s.text !== section.text));
        if (!lore) {
            setLore(true);
            loreRef.current = true;
        }
        onDirtyChange?.(true);
        notify?.(`Added lore section "${section.key}"`, 'success');
    };

    const acceptAllArchitectSections = () => {
        if (!pendingArchitectSections.length) return;
        setLoreSections((rows) => mergeLoreSectionRows(rows, pendingArchitectSections));
        setPendingArchitectSections([]);
        if (!lore) {
            setLore(true);
            loreRef.current = true;
        }
        onDirtyChange?.(true);
        notify?.('Added all suggested lore sections', 'success');
    };

    const acceptArchitectTechnique = (suggestion, index) => {
        const row = normalizeTechniqueSuggestion(suggestion);
        if (!row) return;
        setPendingTechniqueProvision((prev) => [...prev, row]);
        stageTechniqueIds([row.id || row.name]);
        setTechniqueSuggest((rows) => rows.filter((_, j) => j !== index));
        ensureMechanicsEnabled();
        onDirtyChange?.(true);
    };

    const acceptAllArchitectTechniques = () => {
        if (!techniqueSuggest.length) return;
        const rows = techniqueSuggest.map(normalizeTechniqueSuggestion).filter(Boolean);
        setPendingTechniqueProvision((prev) => [...prev, ...rows]);
        stageTechniqueIds(rows.map((row) => row.id || row.name));
        setTechniqueSuggest([]);
        ensureMechanicsEnabled();
        onDirtyChange?.(true);
        notify?.(`Staged ${rows.length} technique(s). Save world to commit.`, 'info');
    };

    const acceptArchitectItem = (suggestion, index) => {
        const row = normalizeItemSuggestion(suggestion);
        if (!row) return;
        setPendingItemProvision((prev) => [...prev, row]);
        stageItemIds([row.id || row.name]);
        setItemSuggest((rows) => rows.filter((_, j) => j !== index));
        ensureMechanicsEnabled();
        onDirtyChange?.(true);
    };

    const acceptAllArchitectItems = () => {
        if (!itemSuggest.length) return;
        const rows = itemSuggest.map(normalizeItemSuggestion).filter(Boolean);
        setPendingItemProvision((prev) => [...prev, ...rows]);
        stageItemIds(rows.map((row) => row.id || row.name));
        setItemSuggest([]);
        ensureMechanicsEnabled();
        onDirtyChange?.(true);
        notify?.(`Staged ${rows.length} item(s). Save world to commit.`, 'info');
    };

    const acceptArchitectLocation = (suggestion, index) => {
        const row = normalizeLocationSuggestion(suggestion);
        if (!row) return;
        setLocationRows((rows) => [
            ...rows,
            { _clientId: `loc-arch-${Date.now()}-${index}`, id: '', ...row },
        ]);
        setLocationSuggest((rows) => rows.filter((_, j) => j !== index));
        onDirtyChange?.(true);
    };

    const acceptAllArchitectLocations = () => {
        if (!locationSuggest.length) return;
        const rows = locationSuggest.map(normalizeLocationSuggestion).filter(Boolean);
        setLocationRows((current) => [
            ...current,
            ...rows.map((row, i) => ({ _clientId: `loc-arch-${Date.now()}-${i}`, id: '', ...row })),
        ]);
        setLocationSuggest([]);
        onDirtyChange?.(true);
        notify?.(`Added ${rows.length} location(s). Save world to commit.`, 'info');
    };

    const acceptArchitectCharacter = (suggestion, index) => {
        const row = normalizeCharacterSuggestion(suggestion);
        if (!row) return;
        setPendingCharacterProvision((prev) => [...prev, row]);
        setCharacterSuggest((rows) => rows.filter((_, j) => j !== index));
        onDirtyChange?.(true);
    };

    const acceptAllArchitectCharacters = () => {
        if (!characterSuggest.length) return;
        const rows = characterSuggest.map(normalizeCharacterSuggestion).filter(Boolean);
        setPendingCharacterProvision((prev) => [...prev, ...rows]);
        setCharacterSuggest([]);
        onDirtyChange?.(true);
        notify?.(`Staged ${rows.length} character(s). Save world to commit.`, 'info');
    };

    const addSchemaSuggestion = (s, index) => {
        setSchemaRows((rows) => [
            ...rows,
            {
                name: s.name,
                type: s.type || 'text',
                values: Array.isArray(s.values) ? s.values : [],
            },
        ]);
        setSchemaSuggest((x) => x.filter((_, j) => j !== index));
    };

    const inWorldChars = worldCharIds.map((cid) => {
        const found = (allCharacters || []).find((c) => c.char_id === cid);
        return found || { char_id: cid, name: cid };
    });
    const linkTechnique = (technique) => {
        if (!technique?.id || techniqueIds.includes(technique.id)) return;
        registerLinkedTechnique(technique);
        onDirtyChange?.(true);
    };

    const unlinkTechnique = (tid) => {
        setTechniqueIds((ids) => ids.filter((id) => id !== tid));
        onDirtyChange?.(true);
    };

    const linkItem = (item) => {
        if (!item?.id || itemIds.includes(item.id)) return;
        registerLinkedItem(item);
        onDirtyChange?.(true);
    };

    const unlinkItem = (iid) => {
        setItemIds((ids) => ids.filter((id) => id !== iid));
        onDirtyChange?.(true);
    };

    const linkTrack = (track) => {
        if (!track?.id || trackIds.includes(track.id)) return;
        setTrackIds((ids) => [...ids, track.id]);
        setTracks((prev) => {
            const list = Array.isArray(prev) ? prev : [];
            return list.some((t) => t.id === track.id) ? list : [...list, track];
        });
        onDirtyChange?.(true);
    };

    const runCatalogVerify = async () => {
        if (!worldId) return;
        try {
            const res = await fetch(
                `${base}/api/studio/world/${encodeURIComponent(worldId)}/catalog-verify`,
                {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({
                        query: techniqueIds[0] || 'technique',
                        allowed_techniques: techniqueIds,
                        top_k: 5,
                    }),
                },
            );
            if (!res.ok) {
                notify?.(await res.text() || 'Catalog verify failed', 'error');
                return;
            }
            const data = await res.json();
            const hits = data.retrieval_hits?.length ?? 0;
            const resolved = data.resolved_technique_count ?? 0;
            notify?.(
                `Catalog OK: ${resolved} techniques loaded, ${hits} retrieval hit(s) for probe query`,
                hits > 0 || resolved > 0 ? 'success' : 'warning',
            );
        } catch (e) {
            notify?.(String(e?.message || e), 'error');
        }
    };

    const unlinkTrack = (tid) => {
        setTrackIds((ids) => ids.filter((id) => id !== tid));
        onDirtyChange?.(true);
    };

    const createWorldBundle = async () => {
        const slug = idForWorld(worldSlugDraft) || idForWorld(displayName);
        if (!slug) {
            notify?.('Enter a world id (letters, numbers, underscores).', 'warning');
            return;
        }
        if (!idForWorld(worldSlugDraft) && idForWorld(displayName)) {
            setWorldSlugDraft(slug);
        }
        const name = (displayName || '').trim() || slug;
        setCreateBusy(true);
        try {
            const alreadyProvisioned = provisionedWorldIdRef.current === slug;
            let createdId = alreadyProvisioned ? slug : '';
            if (!alreadyProvisioned) {
                const res = await fetch(`${base}/api/authoring/create-world`, {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({
                        world_slug: slug,
                        display_name: name,
                        system_directive: '',
                        narrator_style: '',
                        setting_blob: '',
                        overwrite: false,
                    }),
                });
                const txt = await res.text();
                if (!res.ok) {
                    notify?.(txt || `Create failed (${res.status})`, 'error');
                    return;
                }
                let j = {};
                try {
                    j = JSON.parse(txt);
                } catch {
                    /* ignore */
                }
                createdId = String(j.world || slug).trim().toLowerCase();
                provisionedWorldIdRef.current = createdId;
            }
            // Persist architect/form draft before parent remounts onto the new world.
            const mergedLore = pendingArchitectSections.length
                ? mergeLoreSectionRows(loreSections, pendingArchitectSections)
                : loreSections;
            const saved = await persistWorldForm({
                silent: true,
                targetWorldId: createdId,
                draft: {
                    loreSections: mergedLore,
                    pendingTechniqueProvision,
                    pendingItemProvision,
                    pendingCharacterProvision,
                    enableMechanics: mechanics || Boolean(pendingTechniqueProvision.length || pendingItemProvision.length),
                },
            });
            notify?.(saved ? 'World created' : 'World created (some fields may need a re-save)', saved ? 'success' : 'warning');
            if (!saved) {
                onDirtyChange?.(true);
                return;
            }
            provisionedWorldIdRef.current = '';
            onWorldCreated?.(createdId);
        } catch (e) {
            notify?.(String(e), 'error');
            if (provisionedWorldIdRef.current) onDirtyChange?.(true);
        } finally {
            setCreateBusy(false);
        }
    };

    const handleDeleteWorld = async () => {
        if (!worldId || isNewWorld) return;
        const ok = await modalConfirm({
            title: 'Delete world',
            message: `Delete "${displayName || worldId}" (${worldId})?`,
            confirmText: 'Delete world',
            type: 'danger',
        });
        if (!ok) return;
        try {
            const res = await fetch(`${base}/api/studio/world/delete`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ world_id: worldId }),
            });
            const txt = await res.text();
            if (!res.ok) {
                notify?.(txt || `Delete failed (${res.status})`, 'error');
                return;
            }
            notify?.('World deleted', 'success');
            onWorldDeleted?.();
        } catch (e) {
            notify?.(String(e), 'error');
        }
    };

    const enterWorldJson = () => {
        if (!worldId) return;
        const loreObj = {};
        if (introMessage?.trim()) loreObj.intro_message = introMessage;
        for (const row of loreSections) {
            const k = String(row.key || '').trim();
            if (k) loreObj[k] = row.text ?? '';
        }
        setJsonText(jsonEditorValue(loreObj));
        setJsonErr('');
        setJsonMode(true);
    };

    const exitWorldJsonMode = () => {
        if (jsonText.trim()) {
            try {
                const parsed = JSON.parse(jsonText);
                const err = applyLoreDraft(parsed, { syncForm: true });
                if (err) {
                    setJsonErr(err);
                    return;
                }
                setJsonErr('');
            } catch (e) {
                setJsonErr(e?.message || 'Invalid JSON');
                return;
            }
        }
        setJsonMode(false);
    };

    const handleImportConfig = useCallback((parsed) => applyConfigDraft(parsed), [applyConfigDraft]);

    const handleImportLore = useCallback((parsed) => applyLoreDraft(parsed), [applyLoreDraft]);

    const architectJsonItems = useMemo(() => ([
        {
            label: 'config.json',
            placeholder: WORLD_JSON_EXAMPLES.config,
            onApply: handleImportConfig,
        },
        {
            label: 'world.json',
            placeholder: WORLD_JSON_EXAMPLES.world,
            onApply: handleImportLore,
        },
    ]), [handleImportConfig, handleImportLore]);

    const buildConfigSnapshot = useCallback(() => {
        const patch = configPatchFromSimulation(simulation);
        const snap = {
            world_name: displayName || undefined,
            mechanics,
            lore: true,
            ...patch,
        };
        const schema = schemaRows.filter((r) => String(r.name || '').trim());
        if (schema.length) snap.character_schema = schema;
        return snap;
    }, [simulation, displayName, mechanics, lore, schemaRows]);

    const enterTechJson = () => {
        setTechJsonText(jsonEditorValue(techniquePatches));
        setTechJsonErr('');
        setTechJsonMode(true);
    };

    const exitTechJson = () => {
        if (techJsonText.trim()) {
            try {
                applyTechniqueJsonDraft(JSON.parse(techJsonText));
                setTechJsonErr('');
            } catch (e) {
                setTechJsonErr(e?.message || String(e));
                return;
            }
        }
        setTechJsonMode(false);
    };

    const toggleTechJson = () => {
        if (techJsonMode) exitTechJson();
        else enterTechJson();
    };

    const enterItemJson = () => {
        setItemJsonText(jsonEditorValue(itemPatches));
        setItemJsonErr('');
        setItemJsonMode(true);
    };

    const exitItemJson = () => {
        if (itemJsonText.trim()) {
            try {
                applyItemJsonDraft(JSON.parse(itemJsonText));
                setItemJsonErr('');
            } catch (e) {
                setItemJsonErr(e?.message || String(e));
                return;
            }
        }
        setItemJsonMode(false);
    };

    const toggleItemJson = () => {
        if (itemJsonMode) exitItemJson();
        else enterItemJson();
    };

    const worldFieldHidden = (id) => narrow && mobileSection !== id;

    return (
        <div className={`et-studio-editor et-studio-editor--world${narrow ? ' et-studio-editor--mobile-pager' : ''}`}>
            <div
                className="et-studio-editor__col et-studio-editor__col--seed"
                data-et-tour="studio-world-seed"
                hidden={narrow && mobileSection !== 'generate' && mobileSection !== 'layers'}
            >
                <NarrativeSeed
                    generateWhat="world"
                    defaultOpen
                    value={seed}
                    onChange={(v) => {
                        setSeed(v);
                        onDirtyChange?.(true);
                    }}
                    onRunArchitect={runArchitect}
                    architectBusy={architectBusy}
                    architectStatus={architectStatus}
                    canRunArchitect
                    apiBase={apiBase}
                    placeholder="Paste a premise, wiki page, or https link…"
                >
                    {worldId ? (
                        <ArchitectJsonImportBar items={architectJsonItems} />
                    ) : null}
                </NarrativeSeed>
                <ArchitectPendingPanel
                    worldDraft={pendingWorldDraft}
                    sections={pendingArchitectSections}
                    schemaSuggest={schemaSuggest}
                    techniqueSuggest={techniqueSuggest}
                    itemSuggest={itemSuggest}
                    locationSuggest={locationSuggest}
                    characterSuggest={characterSuggest}
                    formFilled
                    acceptBusy={applyArchitectBusy}
                    onAcceptSection={acceptArchitectSection}
                    onAcceptAllSections={acceptAllArchitectSections}
                    onDismissSection={(i) => setPendingArchitectSections((x) => x.filter((_, j) => j !== i))}
                    onAddSchemaField={addSchemaSuggestion}
                    onDismissSchema={(i) => setSchemaSuggest((x) => x.filter((_, j) => j !== i))}
                    onAcceptTechnique={acceptArchitectTechnique}
                    onAcceptAllTechniques={acceptAllArchitectTechniques}
                    onDismissTechnique={(i) => setTechniqueSuggest((x) => x.filter((_, j) => j !== i))}
                    onAcceptItem={acceptArchitectItem}
                    onAcceptAllItems={acceptAllArchitectItems}
                    onDismissItem={(i) => setItemSuggest((x) => x.filter((_, j) => j !== i))}
                    onAcceptLocation={acceptArchitectLocation}
                    onAcceptAllLocations={acceptAllArchitectLocations}
                    onDismissLocation={(i) => setLocationSuggest((x) => x.filter((_, j) => j !== i))}
                    onAcceptCharacter={acceptArchitectCharacter}
                    onAcceptAllCharacters={acceptAllArchitectCharacters}
                    onDismissCharacter={(i) => setCharacterSuggest((x) => x.filter((_, j) => j !== i))}
                    onDismissAll={() => {
                        setPendingArchitectSections([]);
                        setPendingWorldDraft(null);
                        setSchemaSuggest([]);
                        setTechniqueSuggest([]);
                        setItemSuggest([]);
                        setLocationSuggest([]);
                        setCharacterSuggest([]);
                    }}
                />
                {worldId ? (
                    <StudioPanelGroup title="Characters" mark="Optional" defaultOpen={false} trail={inWorldChars.length ? String(inWorldChars.length) : null}>
                        <CustomSelect
                            value=""
                            placeholder="Link library character..."
                            searchable
                            sortOptions
                            searchPlaceholder="Search characters…"
                            options={(allCharacters || [])
                                .filter((c) => String(c.type || '').toLowerCase() !== 'persona')
                                .filter((c) => !worldCharIds.includes(c.char_id))
                                .map((c) => {
                                    const also = Array.isArray(c.linked_worlds) ? c.linked_worlds.filter((w) => w !== worldId) : [];
                                    const suffix = also.length ? `, also in ${also.join(', ')}` : '';
                                    return {
                                        label: `${c.name} (library${suffix})`,
                                        value: c.char_id,
                                    };
                                })}
                            onChange={handleLinkCharacter}
                        />
                        <div className="et-studio-nav-scroll et-studio-nav-scroll--in-pane">
                            {inWorldChars.length === 0 ? <p className="et-studio-muted">None</p> : null}
                            <EtRowList>
                                {inWorldChars.map((c) => {
                                    const charLint = lintIssuesForChar(c.char_id);
                                    const charLintErr = charLint.filter((i) => i.severity === 'error');
                                    return (
                                        <StudioCharacterRow
                                            key={c.char_id}
                                            entry={c}
                                            name={c.name}
                                            apiBase={base}
                                            worldId={worldId}
                                            titleAttr={charLintErr.map((i) => i.message).join('\n')}
                                            onClick={() => onSelectCharacter(worldId, c.char_id)}
                                            actions={(
                                                <>
                                                    <GhostButton
                                                        className="et-icon-action"
                                                        onClick={() => onSelectCharacter(worldId, c.char_id)}
                                                        title="Edit character"
                                                        aria-label="Edit character"
                                                    >
                                                        <Icons.Edit aria-hidden />
                                                    </GhostButton>
                                                    <GhostButton
                                                        className="et-icon-action et-icon-action--remove"
                                                        onClick={() => handleUnlinkCharacter(c.char_id)}
                                                        title="Remove from world"
                                                        aria-label="Remove from world"
                                                    >
                                                        <Icons.Trash aria-hidden />
                                                    </GhostButton>
                                                </>
                                            )}
                                        >
                                            <div className="et-row__line">
                                                <span
                                                    className="et-row__title"
                                                    title={charLintErr.map((i) => i.message).join('\n')}
                                                >
                                                    {c.name}
                                                    {charLintErr.length ? (
                                                        <span
                                                            className="et-studio-lint-warn"
                                                            title={charLintErr.map((i) => i.message).join('\n')}
                                                        >
                                                            !
                                                        </span>
                                                    ) : null}
                                                </span>
                                            </div>
                                        </StudioCharacterRow>
                                    );
                                })}
                            </EtRowList>
                        </div>
                    </StudioPanelGroup>
                ) : (
                    <StudioPanelGroup title="Characters" mark="Optional" defaultOpen={false}>
                        <p className="et-studio-muted">Create the world first.</p>
                    </StudioPanelGroup>
                )}
                {worldId ? (
                    <>
                        {mechanics ? (
                            <StudioPanelGroup
                                title="Techniques"
                                mark="Optional"
                                defaultOpen={false}
                                rootRef={techniquesRef}
                                trail={techniqueIds.length ? String(techniqueIds.length) : null}
                                actions={(
                                    <>
                                        <JsonToggleButton active={techJsonMode} onClick={() => { void toggleTechJson(); }} title="techniques.json patches" />
                                        {techniqueIds.length > 0 ? (
                                            <GhostButton
                                                type="button"
                                                className="et-studio-btn et-studio-btn--sm"
                                                onClick={() => { void runCatalogVerify(); }}
                                                title="Probe catalog load and retrieval"
                                            >
                                                Test catalog
                                            </GhostButton>
                                        ) : null}
                                    </>
                                )}
                            >
                                {techJsonMode ? (
                                    <JsonEditorPane
                                        value={techJsonText}
                                        onChange={(e) => { setTechJsonText(e.target.value); setTechJsonErr(''); }}
                                        error={techJsonErr}
                                        placeholder={WORLD_JSON_EXAMPLES.technique_patches}
                                        rows={12}
                                    />
                                ) : (
                                <>
                                <EntityCombobox
                                    apiBase={apiBase}
                                    endpoint="/api/library/techniques"
                                    placeholder="Search techniques..."
                                    onSelect={(t) => { if (!techniqueIds.includes(t.id)) linkTechnique(t); }}
                                    onCreatenew={() => window.dispatchEvent(new CustomEvent('forge', { detail: 'technique' }))}
                                />
                                <div ref={techScrollRef} className="et-studio-nav-scroll et-studio-nav-scroll--sm">
                                    <EtRowList>
                                        {techniqueIds.map((tid) => {
                                            const t = techniques[tid];
                                            return (
                                                <EtRowItem key={tid}>
                                                    <EtRow
                                                        size="sm"
                                                        actions={(
                                                            <GhostButton
                                                                type="button"
                                                                className="et-icon-action et-icon-action--remove"
                                                                onClick={() => unlinkTechnique(tid)}
                                                                title="Remove technique"
                                                                aria-label="Remove technique"
                                                            >
                                                                <Icons.Trash aria-hidden />
                                                            </GhostButton>
                                                        )}
                                                    >
                                                        <EtRowLine
                                                            title={t?.name || tid}
                                                            trail={(t?.tags || []).length ? (t.tags).join(', ') : null}
                                                        />
                                                    </EtRow>
                                                </EtRowItem>
                                            );
                                        })}
                                    </EtRowList>
                                </div>
                                </>
                                )}
                            </StudioPanelGroup>
                        ) : null}
                        {mechanics ? (
                            <StudioPanelGroup
                                title="Items"
                                mark="Optional"
                                defaultOpen={false}
                                rootRef={itemsRef}
                                trail={itemIds.length ? String(itemIds.length) : null}
                                actions={<JsonToggleButton active={itemJsonMode} onClick={() => { void toggleItemJson(); }} title="items.json patches" />}
                            >
                                {itemJsonMode ? (
                                    <JsonEditorPane
                                        value={itemJsonText}
                                        onChange={(e) => { setItemJsonText(e.target.value); setItemJsonErr(''); }}
                                        error={itemJsonErr}
                                        placeholder={WORLD_JSON_EXAMPLES.item_patches}
                                        rows={12}
                                    />
                                ) : (
                                <>
                                <EntityCombobox
                                    apiBase={apiBase}
                                    endpoint="/api/library/items"
                                    placeholder="Search items..."
                                    onSelect={(it) => { if (!itemIds.includes(it.id)) linkItem(it); }}
                                    onCreatenew={() => window.dispatchEvent(new CustomEvent('forge', { detail: 'item' }))}
                                />
                                <div className="et-studio-nav-scroll et-studio-nav-scroll--sm">
                                    <EtRowList>
                                        {itemIds.map((iid) => {
                                            const it = items[iid];
                                            return (
                                                <EtRowItem key={iid}>
                                                    <EtRow
                                                        size="sm"
                                                        lead={it?.image ? (
                                                            <img
                                                                src={`${base}${it.image}`}
                                                                alt=""
                                                                className="et-row__thumb"
                                                            />
                                                        ) : null}
                                                        actions={(
                                                            <GhostButton
                                                                type="button"
                                                                className="et-icon-action et-icon-action--remove"
                                                                onClick={() => unlinkItem(iid)}
                                                                title="Remove item"
                                                                aria-label="Remove item"
                                                            >
                                                                <Icons.Trash aria-hidden />
                                                            </GhostButton>
                                                        )}
                                                    >
                                                        <EtRowLine
                                                            title={it?.name || iid}
                                                            trail={it?.slot || null}
                                                        />
                                                    </EtRow>
                                                </EtRowItem>
                                            );
                                        })}
                                    </EtRowList>
                                </div>
                                </>
                                )}
                            </StudioPanelGroup>
                        ) : null}
                        <StudioPanelGroup
                            title="Tracks"
                            mark="Optional"
                            defaultOpen={false}
                            rootRef={tracksSectionRef}
                            trail={trackIds.length ? String(trackIds.length) : null}
                        >
                            <EntityCombobox
                                apiBase={apiBase}
                                endpoint="/api/library/tracks"
                                placeholder="Search tracks..."
                                onSelect={(t) => { if (!trackIds.includes(t.id)) linkTrack(t); }}
                                onCreatenew={() => window.dispatchEvent(new CustomEvent('forge', { detail: 'track' }))}
                            />
                            <div ref={trackScrollRef} className="et-studio-nav-scroll et-studio-nav-scroll--sm">
                                {trackIds.length === 0 ? <p className="et-studio-muted">No linked tracks yet.</p> : null}
                                <EtRowList>
                                    {trackIds.map((tid) => (
                                        <EtRowItem key={tid}>
                                            <EtRow
                                                size="sm"
                                                actions={(
                                                    <GhostButton
                                                        type="button"
                                                        className="et-icon-action et-icon-action--remove"
                                                        onClick={() => unlinkTrack(tid)}
                                                        title="Remove track"
                                                        aria-label="Remove track"
                                                    >
                                                        <Icons.Trash aria-hidden />
                                                    </GhostButton>
                                                )}
                                            >
                                                <span className="et-row__title">{tid}</span>
                                            </EtRow>
                                        </EtRowItem>
                                    ))}
                                </EtRowList>
                            </div>
                        </StudioPanelGroup>
                        {schemaBanner ? <StudioBanner variant="warn">{schemaBanner}</StudioBanner> : null}
                        <SchemaEditor
                            rows={schemaRows}
                            onChange={(r) => { setSchemaRows(r); onDirtyChange?.(true); }}
                            onJsonModeChange={(active) => {
                                schemaJsonModeRef.current = active;
                            }}
                        />
                    </>
                ) : null}
            </div>
            <div className="et-studio-editor__col et-studio-editor__col--fields" data-et-tour="studio-world-fields">
                {narrow && mobileSection === null ? (
                    <StudioMobileSectionNav sections={WORLD_MOBILE_SECTIONS} onSelect={setMobileSection} />
                ) : null}
                {narrow && mobileSection ? (
                    <GhostButton
                        type="button"
                        className="et-studio-mobile-back"
                        onClick={() => setMobileSection(null)}
                    >
                        Sections
                    </GhostButton>
                ) : null}
                {worldLoadError ? (
                    <StudioBanner variant="err">
                        {worldLoadError}
                        {' '}
                        <GhostButton type="button" className="et-studio-btn et-studio-btn--sm" onClick={() => void load()}>
                            Retry
                        </GhostButton>
                    </StudioBanner>
                ) : null}
                <div className="et-studio-editor__head">
                    <h2 className="et-studio-h2">World</h2>
                    {!isNewWorld ? (
                        <div className="et-studio-editor__head-actions" data-et-tour="studio-world-toolbar">
                            <div className="et-studio-editor__head-primary-actions">
                                {worldId ? (
                                    <>
                                        <PrimaryButton
                                            type="button"
                                            className="et-studio-btn et-studio-btn--primary"
                                            disabled={saveState === 'saving' || loadFailed}
                                            onClick={() => void saveWorld()}
                                        >
                                            {saveState === 'saving' ? 'Saving…' : saveState === 'ok' ? 'Saved' : 'Save World'}
                                        </PrimaryButton>
                                        <GhostButton
                                            type="button"
                                            className="et-studio-btn et-studio-btn--sm"
                                            disabled={lintBusy}
                                            onClick={() => void runLint(false)}
                                        >
                                            {lintBusy ? 'Linting…' : 'Lint'}
                                        </GhostButton>
                                        {/* Desktop-only, like every JSON surface
                                            (components/JsonPasteImport.jsx). */}
                                        {!narrow ? (
                                            <>
                                                <GhostButton
                                                    type="button"
                                                    className={STUDIO_TOOLBAR_BTN_CLASS}
                                                    onClick={() => (jsonMode ? exitWorldJsonMode() : enterWorldJson())}
                                                >
                                                    {jsonMode ? 'Form' : 'JSON'}
                                                </GhostButton>
                                                <GhostButton
                                                    type="button"
                                                    className="et-studio-btn et-studio-btn--sm"
                                                    disabled={exportBusy}
                                                    onClick={() => void handleExportWorld()}
                                                >
                                                    {exportBusy ? 'Exporting…' : 'Export'}
                                                </GhostButton>
                                                <GhostButton
                                                    type="button"
                                                    className="et-studio-btn et-studio-btn--sm"
                                                    disabled={importBusy}
                                                    onClick={() => importFileRef.current?.click()}
                                                >
                                                    {importBusy ? 'Importing…' : 'Import'}
                                                </GhostButton>
                                            </>
                                        ) : null}
                                    </>
                                ) : null}
                                <input
                                    ref={importFileRef}
                                    type="file"
                                    accept=".etw,application/zip"
                                    className="et-studio-hidden-input"
                                    onChange={(e) => {
                                        const f = e.target.files?.[0];
                                        if (f) void handleImportWorldFile(f);
                                    }}
                                />
                            </div>
                        </div>
                    ) : (
                        <div className="et-studio-editor__head-actions et-studio-world-create-actions">
                            {typeof onCancelNewWorld === 'function' ? (
                                <GhostButton type="button" className="et-studio-btn" disabled={createBusy} onClick={() => onCancelNewWorld()}>
                                    Cancel
                                </GhostButton>
                            ) : null}
                            <PrimaryButton
                                type="button"
                                className="et-studio-btn et-studio-btn--primary"
                                disabled={
                                    createBusy
                                    || !(idForWorld(worldSlugDraft) || idForWorld(displayName))
                                }
                                onClick={() => void createWorldBundle()}
                            >
                                {createBusy ? 'Creating…' : 'Create world'}
                            </PrimaryButton>
                        </div>
                    )}
                </div>
                {architectErr ? <StudioBanner variant="err">{architectErr}</StudioBanner> : null}
                <StudioIntegrityBanner
                    issues={lintIssues}
                    onFix={fixLintIssue}
                    busy={lintBusy}
                />
                {jsonMode && !isNewWorld && !narrow ? (
                    <div className="et-studio-json-editor">
                        {jsonErr ? <StudioBanner variant="err">{jsonErr}</StudioBanner> : null}
                        <textarea
                            className="et-studio-textarea et-studio-textarea--json"
                            value={jsonText}
                            onChange={(e) => { setJsonText(e.target.value); setJsonErr(''); }}
                            rows={28}
                            spellCheck={false}
                            placeholder={WORLD_JSON_EXAMPLES.world}
                        />
                    </div>
                ) : (
                <div hidden={narrow && mobileSection === null}>
                <div hidden={worldFieldHidden('identity')}>
                <StudioPanelGroup title="World identity" flush>
                        {isNewWorld ? (
                            <label className="et-studio-field">
                                <FieldLabel required>World id</FieldLabel>
                                <input
                                    type="text"
                                    className="et-studio-input"
                                    placeholder="my_world"
                                    value={worldSlugDraft}
                                    onChange={(e) => setWorldSlugDraft(e.target.value)}
                                    autoComplete="off"
                                    spellCheck={false}
                                />
                                {idForWorld(worldSlugDraft) ? (
                                    <span className="et-studio-field__hint">
                                        Saved as <code className="font-mono">{idForWorld(worldSlugDraft)}</code>
                                    </span>
                                ) : null}
                            </label>
                        ) : null}

                        <CoverUpload
                            apiBase={apiBase}
                            worldId={worldId}
                            coverUrl={coverImage}
                            name={displayName || worldId}
                            notify={notify}
                            disabled={isNewWorld || !worldId}
                            onCoverSaved={(url) => {
                                setCoverImage(url);
                                onDirtyChange?.(true);
                            }}
                        />

                        <label className="et-studio-field">
                            <FieldLabel required>Display name</FieldLabel>
                            <input
                                type="text"
                                className="et-studio-input"
                                placeholder={isNewWorld ? idForWorld(worldSlugDraft) || 'My world' : undefined}
                                value={displayName}
                                onChange={(e) => {
                                    setDisplayName(e.target.value);
                                    onDirtyChange?.(true);
                                }}
                                autoComplete="off"
                            />
                        </label>
                </StudioPanelGroup>
                </div>
                <div hidden={worldFieldHidden('layers')}>
                <WorldLoreLayersPanel
                    sim={simulation}
                    onChange={(next) => { setSimulation(next); onDirtyChange?.(true); }}
                    showMechanics={mechanics}
                    onMechanicsChange={(v) => {
                        setMechanics(v);
                        onDirtyChange?.(true);
                    }}
                />
                <WorldSimulationPanel
                    apiBase={apiBase}
                    sim={simulation}
                    onChange={(next) => { setSimulation(next); onDirtyChange?.(true); }}
                    showMechanics={mechanics}
                    introMessage={introMessage}
                    onIntroMessageChange={(v) => {
                        setIntroMessage(v);
                        onDirtyChange?.(true);
                    }}
                    onImportConfig={handleImportConfig}
                    getConfigSnapshot={buildConfigSnapshot}
                    onConfigJsonApply={applyConfigDraft}
                    onJsonModeChange={(active) => {
                        configJsonModeRef.current = active;
                    }}
                />

                <LoreSectionsEditor
                    sections={loreSections}
                    onChange={(rows) => { setLoreSections(rows); onDirtyChange?.(true); }}
                    onJsonModeChange={(active) => {
                        loreSectionsJsonModeRef.current = active;
                    }}
                />

                {worldId ? (
                    <>
                <LocationsEditor
                    locations={locationRows}
                    onChange={(rows) => { setLocationRows(rows); onDirtyChange?.(true); }}
                    holders={[...factionRows, ...inWorldChars].map((row) => String(row.name || '').trim()).filter(Boolean)}
                />

                <FactionsEditor
                    factions={factionRows}
                    onChange={(rows) => { setFactionRows(rows); onDirtyChange?.(true); }}
                    roster={inWorldChars}
                />

                <SecretsEditor
                    secrets={secretRows}
                    onChange={(rows) => { setSecretRows(rows); onDirtyChange?.(true); }}
                />

                <StorylinesEditor
                    storylines={storylineRows}
                    onChange={(rows) => { setStorylineRows(rows); onDirtyChange?.(true); }}
                    names={[...factionRows, ...inWorldChars].map((row) => String(row.name || '').trim()).filter(Boolean)}
                    places={locationRows.map((row) => String(row.name || '').trim()).filter(Boolean)}
                />

                <ScenariosEditor
                    scenarios={scenarioRows}
                    onChange={(rows) => { setScenarioRows(rows); onDirtyChange?.(true); }}
                    roster={inWorldChars}
                    locations={locationRows}
                    apiBase={base}
                    worldId={worldId}
                />

                <HardRulesEditor
                    hardRules={hardRuleRows}
                    onChange={(rows) => { setHardRuleRows(rows); onDirtyChange?.(true); }}
                />

                <EntityTriggersEditor
                    data={worldLoreData}
                    onChange={(next) => { setWorldLoreData(next); onDirtyChange?.(true); }}
                />

                        <div className="et-studio-danger-zone">
                            <GhostButton
                                type="button"
                                className="et-studio-btn et-studio-btn--danger et-btn--danger"
                                onClick={() => void handleDeleteWorld()}
                            >
                                Delete world
                            </GhostButton>
                        </div>
                    </>
                ) : (
                    <p className="et-studio-muted mt-4" style={{ maxWidth: '26rem', lineHeight: 1.45 }}>
                        Generate with AI first if you like, then create the world to save locations, cast, and catalog links.
                    </p>
                )}
                </div>
                </div>
                )}
            </div>
        </div>
    );
}
