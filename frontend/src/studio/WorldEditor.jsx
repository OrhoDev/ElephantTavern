import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import GhostButton from '../components/ui/GhostButton';
import PrimaryButton from '../components/ui/PrimaryButton';
import InteractiveItem from '../components/ui/InteractiveItem';
import NarrativeSeed from './components/NarrativeSeed';
import SchemaEditor from './components/SchemaEditor';
import LoreSectionsEditor, { loreSectionsFromWorldRules } from './components/LoreSectionsEditor';
import LocationsEditor from './components/LocationsEditor';
import ScenariosEditor from './components/ScenariosEditor';
import WorldSimulationPanel, { WorldLoreLayersPanel, simulationFromConfig, configPatchFromSimulation } from './components/WorldSimulationPanel';
import ArchitectJsonImportBar, { JsonToggleButton, JsonEditorPane } from './components/JsonPasteImport';
import { STUDIO_TOOLBAR_BTN_CLASS } from './utils/studioToolbarButton';
import ArchitectPendingPanel from './components/ArchitectPendingPanel';
import StudioBanner from './components/StudioBanner';
import StudioPanelGroup from './components/StudioPanelGroup';
import {
    applyWorldDraftToSimulation,
    loreSectionsFromAnalyst,
    loreSectionsFromJson,
    mergeLoreSectionRows,
    normalizeCharacterSchemaRows,
    normalizeItemSuggestion,
    normalizeTechniqueSuggestion,
    postWorldJsonLayer,
    resolveItemJsonDraft,
    resolveTechniqueJsonDraft,
    splitItemJsonImport,
    splitTechniqueJsonImport,
    validateConfigImport,
    validateLoreImport,
    WORLD_JSON_EXAMPLES,
    jsonEditorValue,
    worldDraftFromAnalyst,
    worldDraftHasContent,
} from './utils/_worldImport';
import { importSummary, postBulkLink, postLibraryImport } from './utils/jsonBulk';
import EntityCombobox from '../components/ui/EntityCombobox';
import CoverUpload from './components/CoverUpload';
import CustomSelect from '../components/ui/CustomSelect';
import { Icons } from '../components/ui/Icons';
import { EtRow, EtRowItem, EtRowLine, EtRowList } from '../components/ui/EtRow';
import { useNotifications } from '../context/NotificationContext';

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

function normalizeWorldSlug(raw) {
    return String(raw || '')
        .trim()
        .toLowerCase()
        .replace(/\s+/g, '_')
        .replace(/[^a-z0-9_]/g, '');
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
    onPlayWorld,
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
    const [lore, setLore] = useState(false);
    const [schemaRows, setSchemaRows] = useState([]);
    const [techniques, setTechniques] = useState({});
    const [techniqueIds, setTechniqueIds] = useState([]);
    const [items, setItems] = useState({});
    const [itemIds, setItemIds] = useState([]);
    const [coverImage, setCoverImage] = useState('');
    const [introMessage, setIntroMessage] = useState('');
    const [architectBusy, setArchitectBusy] = useState(false);
    const [architectErr, setArchitectErr] = useState('');
    const [pendingArchitectSections, setPendingArchitectSections] = useState([]);
    const [pendingWorldDraft, setPendingWorldDraft] = useState(null);
    const [techniqueSuggest, setTechniqueSuggest] = useState([]);
    const [itemSuggest, setItemSuggest] = useState([]);
    const [applyArchitectBusy, setApplyArchitectBusy] = useState(false);
    const [schemaSuggest, setSchemaSuggest] = useState([]);
    const [schemaBanner, setSchemaBanner] = useState('');
    const techniquesRef = useRef(null);
    const itemsRef = useRef(null);
    const mechanicsRef = useRef(mechanics);
    const loreRef = useRef(lore);
    const tracksSectionRef = useRef(null);
    const [tracks, setTracks] = useState([]);
    const [trackIds, setTrackIds] = useState([]);
    const [worldCharIds, setWorldCharIds] = useState([]);
    const [worldSlugDraft, setWorldSlugDraft] = useState('');
    const [createBusy, setCreateBusy] = useState(false);
    const [jsonMode, setJsonMode] = useState(false);
    const [jsonText, setJsonText] = useState('');
    const [jsonErr, setJsonErr] = useState('');
    const [simulation, setSimulation] = useState(() => simulationFromConfig({}));
    const [loreSections, setLoreSections] = useState([]);
    const [locationRows, setLocationRows] = useState([]);
    const [scenarioRows, setScenarioRows] = useState([]);
    const [lintIssues, setLintIssues] = useState([]);
    const [lintBusy, setLintBusy] = useState(false);
    const [hasNceIndex, setHasNceIndex] = useState(false);
    const [worldLoreData, setWorldLoreData] = useState({});
    const [examplesData, setExamplesData] = useState({});
    const [techniquePatches, setTechniquePatches] = useState({});
    const [itemPatches, setItemPatches] = useState({});
    const [entityJsonMode, setEntityJsonMode] = useState(false);
    const [entityJsonText, setEntityJsonText] = useState('');
    const [entityJsonErr, setEntityJsonErr] = useState('');
    const [examplesJsonMode, setExamplesJsonMode] = useState(false);
    const [examplesJsonText, setExamplesJsonText] = useState('');
    const [examplesJsonErr, setExamplesJsonErr] = useState('');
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
        if (!worldId) return;
        const r = await fetch(`${base}/api/studio/world/${encodeURIComponent(worldId)}`);
        if (!r.ok) return;
        const d = await r.json();
        setDisplayName(d.config?.world_name || worldId);
        setMechanics(d.config?.mechanics === true);
        setLore(d.config?.lore === true);
        setSchemaRows(Array.isArray(d.config?.character_schema) ? d.config.character_schema : []);
        setTechniques(d.techniques && typeof d.techniques === 'object' ? d.techniques : {});
        setSeed(worldSeedFromRules(d.world_rules));
        setTracks(Array.isArray(d.tracks) ? d.tracks : []);
        setCoverImage(d.cover_image || '');
        setHasNceIndex(Boolean(d.has_nce_index));
        setIntroMessage(typeof d.world_rules?.intro_message === 'string' ? d.world_rules.intro_message : '');
        setWorldCharIds(Array.isArray(d.characters) ? d.characters : []);
        setTechniqueIds(d.technique_ids || []);
        setItems(d.items && typeof d.items === 'object' ? d.items : {});
        setItemIds(d.item_ids || []);
        setTrackIds(d.track_ids || []);
        lastTechCount.current = (d.technique_ids || []).length;
        lastTrackCount.current = (d.track_ids || []).length;
        setSimulation(simulationFromConfig(d.config));
        setLoreSections(loreSectionsFromWorldRules(d.world_rules));
        setLocationRows(Array.isArray(d.locations) ? d.locations.map((row, i) => ({
            ...row,
            _clientId: row?._clientId || row?.id || `loc-loaded-${i}`,
        })) : []);
        setScenarioRows(Array.isArray(d.starting_scenarios) ? d.starting_scenarios.map((row, i) => ({
            ...row,
            _clientId: row?._clientId || `scenario-loaded-${i}`,
        })) : []);
        setWorldLoreData(d.world_lore && typeof d.world_lore === 'object' ? d.world_lore : {});
        setExamplesData(d.examples && typeof d.examples === 'object' ? d.examples : {});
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
    }, [base, worldId, onDirtyChange]);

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
        if (!worldId || !issue) return;
        const code = String(issue.code || '');
        const humanizeId = (id) => String(id || '')
            .replace(/[-_]+/g, ' ')
            .replace(/\b\w/g, (c) => c.toUpperCase());

        const linkTechniqueToWorld = async (tid) => {
            const res = await fetch(
                `${base}/api/library/techniques/${encodeURIComponent(tid)}/link`,
                {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ world_id: worldId }),
                },
            );
            if (!res.ok) throw new Error(await res.text());
        };

        const linkItemToWorld = async (iid) => {
            const res = await fetch(
                `${base}/api/library/items/${encodeURIComponent(iid)}/link`,
                {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ world_id: worldId }),
                },
            );
            if (!res.ok) throw new Error(await res.text());
        };

        try {
            if (code === 'technique_not_allowed' && issue.technique_id) {
                await linkTechniqueToWorld(issue.technique_id);
                notify?.('Added technique to world allow-list', 'success', 3000);
            } else if (code === 'item_not_allowed' && issue.item_id) {
                await linkItemToWorld(issue.item_id);
                notify?.('Added item to world allow-list', 'success', 3000);
            } else if (code === 'missing_technique' && issue.technique_id) {
                const tid = String(issue.technique_id).trim();
                const createRes = await fetch(`${base}/api/library/techniques`, {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({
                        id: tid,
                        name: humanizeId(tid),
                        description: 'Auto-created from world lint.',
                    }),
                });
                if (!createRes.ok) throw new Error(await createRes.text());
                await linkTechniqueToWorld(tid);
                notify?.('Created technique in library and linked to world', 'success', 3000);
            } else if (code === 'missing_item' && issue.item_id) {
                const iid = String(issue.item_id).trim();
                const createRes = await fetch(`${base}/api/library/items`, {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({
                        id: iid,
                        name: humanizeId(iid),
                        description: 'Auto-created from world lint.',
                    }),
                });
                if (!createRes.ok) throw new Error(await createRes.text());
                await linkItemToWorld(iid);
                notify?.('Created item in library and linked to world', 'success', 3000);
            } else {
                return;
            }
            await reloadCatalogFromServer();
            await runLint(true);
        } catch (e) {
            notify?.(String(e?.message || e), 'error');
        }
    }, [base, worldId, notify, reloadCatalogFromServer, runLint]);

    const handleExportWorld = async () => {
        if (!worldId || exportBusy) return;
        setExportBusy(true);
        try {
            const res = await fetch(`${base}/api/studio/world/${encodeURIComponent(worldId)}/export`);
            if (!res.ok) {
                notify?.(await res.text() || 'Export failed', 'error');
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
            notify?.(`Imported world "${data.world_id}"`, 'success');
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

    const markConfigLayers = useCallback((m, l) => {
        setMechanics(m);
        setLore(l);
        mechanicsRef.current = m;
        loreRef.current = l;
        onDirtyChange?.(true);
    }, [onDirtyChange]);

    const persistWorldForm = useCallback(async ({ silent = true, draft = {} } = {}) => {
        if (!worldId) return false;

        const activeMechanics = draft.enableMechanics ?? mechanics;
        const activeLore = draft.lore ?? lore;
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
        const activeWorldLoreData = draft.worldLoreData ?? worldLoreData;
        const activeExamplesData = draft.examplesData ?? examplesData;
        const activeLoreSections = draft.loreSections ?? loreSections;
        const activeIntroMessage = draft.introMessage ?? introMessage;

        const configRes = await fetch(`${base}/api/studio/world/config`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ world_id: worldId, mechanics: activeMechanics, lore: activeLore }),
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
                world_id: worldId,
                world_name: displayName || undefined,
                ...patch,
            }),
        });
        if (!settingsRes.ok) {
            if (!silent) notify?.(await settingsRes.text() || 'Could not save world settings', 'error');
            return false;
        }
        const loreRes = await fetch(`${base}/api/studio/world/save`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
                world_id: worldId,
                lore_sections: activeLoreSections.filter((s) => String(s.key || '').trim()),
                name: displayName || undefined,
                intro_message: activeIntroMessage,
            }),
        });
        if (!loreRes.ok) {
            if (!silent) notify?.(await loreRes.text() || 'Could not save lore', 'error');
            return false;
        }
        const locRes = await fetch(`${base}/api/studio/world/locations`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
                world_id: worldId,
                locations: locationRows.filter((row) => String(row.name || '').trim()),
            }),
        });
        if (!locRes.ok) {
            if (!silent) notify?.(await locRes.text() || 'Could not save locations', 'error');
            return false;
        }
        const scenarioRes = await fetch(`${base}/api/studio/world/scenarios`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
                world_id: worldId,
                scenarios: scenarioRows
                    .filter((row) => String(row.scenario || '').trim())
                    .map((row) => ({
                        title: String(row.title || '').trim(),
                        scenario: String(row.scenario || '').trim(),
                    })),
            }),
        });
        if (!scenarioRes.ok) {
            if (!silent) notify?.(await scenarioRes.text() || 'Could not save scenarios', 'error');
            return false;
        }
        if (schemaRows.some((r) => String(r.name || '').trim())) {
            const schemaRes = await fetch(`${base}/api/studio/world/schema`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({
                    world_id: worldId,
                    character_schema: schemaRows.filter((r) => r.name?.trim()),
                }),
            });
            if (!schemaRes.ok) {
                if (!silent) notify?.(await schemaRes.text() || 'Could not save character schema', 'error');
                return false;
            }
        }

        if (Object.keys(activePendingTechniqueCatalog).length) {
            try {
                const importData = await postLibraryImport(base, 'techniques', activePendingTechniqueCatalog);
                const ids = Object.keys(activePendingTechniqueCatalog);
                await postBulkLink(base, 'techniques', worldId, ids);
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
                        world_id: worldId,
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
            }
        }
        if (Object.keys(activePendingItemCatalog).length) {
            try {
                const importData = await postLibraryImport(base, 'items', activePendingItemCatalog);
                const ids = Object.keys(activePendingItemCatalog);
                await postBulkLink(base, 'items', worldId, ids);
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
                        world_id: worldId,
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
            }
        }

        if (Object.keys(activeTechniquePatches).length) {
            const techPatchRes = await fetch(`${base}/api/studio/world/technique-patches`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ world_id: worldId, patches: activeTechniquePatches }),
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
                body: JSON.stringify({ world_id: worldId, patches: activeItemPatches }),
            });
            if (!itemPatchRes.ok) {
                if (!silent) notify?.(await itemPatchRes.text() || 'Could not save item patches', 'error');
                return false;
            }
        }

        if (activeWorldLoreData && typeof activeWorldLoreData === 'object' && Object.keys(activeWorldLoreData).length) {
            try {
                await postWorldJsonLayer(base, 'world_lore', worldId, activeWorldLoreData);
            } catch (e) {
                if (!silent) notify?.(String(e?.message || e), 'error');
                return false;
            }
        }
        if (activeExamplesData && typeof activeExamplesData === 'object' && Object.keys(activeExamplesData).length) {
            try {
                await postWorldJsonLayer(base, 'examples', worldId, activeExamplesData);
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
                    body: JSON.stringify({ world_id: worldId }),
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
                await postBulkLink(base, 'techniques', worldId, techToLink);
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
                    body: JSON.stringify({ world_id: worldId }),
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
                await postBulkLink(base, 'items', worldId, itemsToLink);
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
                    body: JSON.stringify({ world_id: worldId }),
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
                body: JSON.stringify({ world_id: worldId }),
            });
            if (!res.ok) {
                if (!silent) notify?.(await res.text() || `Could not link track ${tid}`, 'error');
                return false;
            }
        }

        for (const cid of baseline.worldCharIds) {
            if (!activeWorldCharIds.includes(cid)) {
                const res = await fetch(`${base}/api/studio/character/unlink`, {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ world_id: worldId, char_key: cid }),
                });
                if (!res.ok) {
                    if (!silent) notify?.(await res.text() || `Could not unlink character ${cid}`, 'error');
                    return false;
                }
            }
        }
        for (const cid of activeWorldCharIds) {
            if (!baseline.worldCharIds.includes(cid)) {
                const res = await fetch(`${base}/api/studio/character/link`, {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ world_id: worldId, char_key: cid }),
                });
                if (!res.ok) {
                    if (!silent) notify?.(await res.text() || `Could not link character ${cid}`, 'error');
                    return false;
                }
            }
        }

        baselineCatalogRef.current = {
            techniqueIds: [...activeTechniqueIds],
            itemIds: [...activeItemIds],
            trackIds: [...activeTrackIds],
            worldCharIds: [...activeWorldCharIds],
        };
        setTechniquePatches(activeTechniquePatches);
        setItemPatches(activeItemPatches);
        setPendingTechniqueCatalog({});
        setPendingTechniqueProvision([]);
        setPendingItemCatalog({});
        setPendingItemProvision([]);
        if (draft.enableMechanics) {
            setMechanics(true);
            mechanicsRef.current = true;
        }
        setHasNceIndex(true);
        onDirtyChange?.(false);
        if (!silent) {
            const pendingCount = pendingArchitectSections.length
                + schemaSuggest.length
                + techniqueSuggest.length
                + itemSuggest.length;
            if (pendingCount > 0) {
                notify?.(
                    `World saved. ${pendingCount} Architect suggestion(s) still pending — accept or dismiss each when ready.`,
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
        base, worldId, mechanics, lore, simulation, displayName, loreSections, introMessage,
        locationRows, scenarioRows, schemaRows, techniquePatches, itemPatches, worldLoreData, examplesData,
        techniqueIds, itemIds, trackIds, worldCharIds, pendingTechniqueCatalog, pendingTechniqueProvision,
        pendingItemCatalog, pendingItemProvision, onDirtyChange, notify, runLint, pendingArchitectSections,
        schemaSuggest, techniqueSuggest, itemSuggest, reloadCatalogFromServer, onSchemaSaved,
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
            if (entityJsonMode && entityJsonText.trim()) {
                draft.worldLoreData = JSON.parse(entityJsonText);
            }
            if (examplesJsonMode && examplesJsonText.trim()) {
                draft.examplesData = JSON.parse(examplesJsonText);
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
        const ok = await persistWorldForm({ silent: false, draft });
        if (ok) {
            if (draft.loreSections) setLoreSections(draft.loreSections);
            if (draft.introMessage != null) setIntroMessage(draft.introMessage);
            if (draft.worldLoreData) setWorldLoreData(draft.worldLoreData);
            if (draft.examplesData) setExamplesData(draft.examplesData);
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
            if (draft.suggested_world_name) {
                setDisplayName(draft.suggested_world_name);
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
        if (filled.length) onDirtyChange?.(true);
        return filled;
    };

    const runArchitect = async () => {
        if (!worldId) return;
        setArchitectErr('');
        setArchitectBusy(true);
        try {
            const res = await fetch(`${base}/api/studio/analyst/world`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ seed, world_id: worldId }),
            });
            if (!res.ok) {
                setArchitectErr(await res.text());
                return;
            }
            const d = await res.json();
            const filled = fillFormFromAnalystResponse(d);
            if (!filled.length) {
                notify?.('Architect returned no extractable content. Try a longer seed or check your API key.', 'warning');
            } else {
                notify?.(
                    `Architect: ${filled.join(', ')}. Review suggestions, then click Save World when ready.`,
                    'success',
                );
            }
        } catch (e) {
            setArchitectErr(String(e));
        } finally {
            setArchitectBusy(false);
        }
    };

    const persistWorldDraft = async (draft, nextSim, nextIntro, nextMech, nextLore) => {
        if (!worldId || !draft || !worldDraftHasContent(draft)) return true;
        const patch = configPatchFromSimulation(nextSim);
        const settingsRes = await fetch(`${base}/api/studio/world/settings`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
                world_id: worldId,
                world_name: displayName || undefined,
                ...patch,
            }),
        });
        if (!settingsRes.ok) {
            notify?.(await settingsRes.text() || 'Could not save simulation settings', 'error');
            return false;
        }
        await fetch(`${base}/api/studio/world/config`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ world_id: worldId, mechanics: nextMech, lore: nextLore }),
        });
        if (draft.intro_message) {
            const introRes = await fetch(`${base}/api/studio/world/save`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({
                    world_id: worldId,
                    intro_message: nextIntro,
                    name: displayName || undefined,
                }),
            });
            if (!introRes.ok) {
                notify?.(await introRes.text() || 'Could not save intro message', 'error');
                return false;
            }
        }
        setPendingWorldDraft(null);
        return true;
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

    const provisionAssets = async ({ techniques = [], items = [], silent = false } = {}) => {
        if (!worldId) return { ok: false, data: null };
        const techRows = techniques.map(normalizeTechniqueSuggestion).filter(Boolean);
        const itemRows = items.map(normalizeItemSuggestion).filter(Boolean);
        if (!techRows.length && !itemRows.length) return { ok: false, data: null };

        await ensureMechanicsEnabled();
        const res = await fetch(`${base}/api/studio/provision_assets`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
                world_id: worldId,
                techniques: techRows,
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
            const detail = data.error || data.detail || (typeof data === 'string' ? data : '');
            notify?.(detail || 'Could not provision assets', 'error');
            return { ok: false, data };
        }

        for (const created of data.created_techniques || []) {
            registerLinkedTechnique(created);
        }
        for (const created of data.created_items || []) {
            registerLinkedItem(created);
        }
        onDirtyChange?.(true);

        const errCount = (data.errors || []).length;
        const techCount = (data.created_techniques || []).length;
        const itemCount = (data.created_items || []).length;
        if (!silent) {
            if (errCount) {
                notify?.(`Provisioned ${techCount} technique(s) and ${itemCount} item(s); ${errCount} failed.`, 'warning');
            } else if (techCount || itemCount) {
                notify?.(`Provisioned ${techCount} technique(s) and ${itemCount} item(s).`, 'success');
            }
        }
        return { ok: techCount + itemCount > 0, data };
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
        notify?.(`Staged ${rows.length} technique(s) — click Save World to commit.`, 'info');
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
        notify?.(`Staged ${rows.length} item(s) — click Save World to commit.`, 'info');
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
    const hasLibraryPersonas = (allCharacters || []).some(
        (c) => String(c.type || '').toLowerCase() === 'persona',
    );
    const playerReady = inWorldChars.length > 0 || hasLibraryPersonas;
    const canPlayWorld = inWorldChars.length > 0;
    const lintFixCodes = new Set(['technique_not_allowed', 'item_not_allowed', 'missing_technique', 'missing_item']);
    const lintFixLabel = (issue) => {
        if (issue.code === 'missing_technique' || issue.code === 'missing_item') {
            return `Create ${issue.technique_id || issue.item_id}`;
        }
        return `Add ${issue.technique_id || issue.item_id} to world`;
    };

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
        const slug = normalizeWorldSlug(worldSlugDraft);
        if (!slug) {
            notify?.('Enter a world id (letters, numbers, underscores).', 'warning');
            return;
        }
        const name = (displayName || '').trim() || slug;
        setCreateBusy(true);
        try {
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
            notify?.('World created', 'success');
            onWorldCreated?.(j.world || slug);
        } catch (e) {
            notify?.(String(e), 'error');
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
            lore,
            ...patch,
        };
        const schema = schemaRows.filter((r) => String(r.name || '').trim());
        if (schema.length) snap.character_schema = schema;
        return snap;
    }, [simulation, displayName, mechanics, lore, schemaRows]);

    const enterEntityJson = () => {
        setEntityJsonText(jsonEditorValue(worldLoreData));
        setEntityJsonErr('');
        setEntityJsonMode(true);
    };

    const toggleEntityJson = () => {
        if (entityJsonMode) {
            if (entityJsonText.trim()) {
                try {
                    setWorldLoreData(JSON.parse(entityJsonText));
                    setEntityJsonErr('');
                    onDirtyChange?.(true);
                } catch (e) {
                    setEntityJsonErr(e?.message || 'Invalid JSON');
                    return;
                }
            }
            setEntityJsonMode(false);
        } else {
            enterEntityJson();
        }
    };

    const enterExamplesJson = () => {
        setExamplesJsonText(jsonEditorValue(examplesData));
        setExamplesJsonErr('');
        setExamplesJsonMode(true);
    };

    const toggleExamplesJson = () => {
        if (examplesJsonMode) {
            if (examplesJsonText.trim()) {
                try {
                    setExamplesData(JSON.parse(examplesJsonText));
                    setExamplesJsonErr('');
                    onDirtyChange?.(true);
                } catch (e) {
                    setExamplesJsonErr(e?.message || 'Invalid JSON');
                    return;
                }
            }
            setExamplesJsonMode(false);
        } else {
            enterExamplesJson();
        }
    };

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

    return (
        <div className="et-studio-editor et-studio-editor--world">
            <div className="et-studio-editor__col et-studio-editor__col--seed">
                <NarrativeSeed
                    label="World prose"
                    value={seed}
                    onChange={(v) => {
                        setSeed(v);
                        onDirtyChange?.(true);
                    }}
                    onRunArchitect={runArchitect}
                    architectBusy={architectBusy}
                    canRunArchitect={!!worldId}
                    placeholder="Paste your entire world premise: wiki dump, notes, or prose..."
                >
                    {worldId ? (
                        <ArchitectJsonImportBar items={architectJsonItems} />
                    ) : null}
                </NarrativeSeed>
                {worldId ? (
                    <ArchitectPendingPanel
                        worldDraft={pendingWorldDraft}
                        sections={pendingArchitectSections}
                        schemaSuggest={schemaSuggest}
                        techniqueSuggest={techniqueSuggest}
                        itemSuggest={itemSuggest}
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
                        onDismissAll={() => {
                            setPendingArchitectSections([]);
                            setPendingWorldDraft(null);
                            setSchemaSuggest([]);
                            setTechniqueSuggest([]);
                            setItemSuggest([]);
                        }}
                    />
                ) : null}
                {worldId ? (
                    <section className="et-studio-section">
                        <h3 className="et-studio-h3">Characters in this world</h3>
                        <CustomSelect
                            className="mb-3"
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
                                    const suffix = also.length ? ` — also in ${also.join(', ')}` : '';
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
                                        <EtRowItem key={c.char_id}>
                                            <EtRow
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
                                                <span
                                                    className="et-row__title"
                                                    title={charLintErr.map((i) => i.message).join('\n')}
                                                >
                                                    {c.name}
                                                    {charLintErr.length ? (
                                                        <span className="et-studio-lint-warn" title={charLintErr.map((i) => i.message).join('\n')}>!</span>
                                                    ) : null}
                                                </span>
                                            </EtRow>
                                        </EtRowItem>
                                    );
                                })}
                            </EtRowList>
                        </div>
                    </section>
                ) : (
                    <section className="et-studio-section">
                        <h3 className="et-studio-h3">Characters in this world</h3>
                        <p className="et-studio-muted">Create the world first.</p>
                    </section>
                )}
                {worldId ? (
                    <>
                        {mechanics ? (
                            <div ref={techniquesRef} className="et-studio-section">
                                <div className="et-studio-section-head">
                                    <h3 className="et-studio-h3">Techniques</h3>
                                    <div className="et-library-head__actions">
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
                                    </div>
                                </div>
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
                            </div>
                        ) : null}
                        {mechanics ? (
                            <div ref={itemsRef} className="et-studio-section">
                                <div className="et-studio-section-head">
                                    <h3 className="et-studio-h3">Items</h3>
                                    <div className="et-library-head__actions">
                                        <JsonToggleButton active={itemJsonMode} onClick={() => { void toggleItemJson(); }} title="items.json patches" />
                                    </div>
                                </div>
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
                            </div>
                        ) : null}
                        <section ref={tracksSectionRef} className="et-studio-section">
                            <h3 className="et-studio-h3">Music tracks</h3>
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
                        </section>
                        <section className="et-studio-section et-studio-section--schema">
                                {!lore ? (
                                    <p className="et-studio-muted et-studio-field__hint">Enable Lore layer in the right panel before schema fields show up in play</p>
                                ) : null}
                                {schemaBanner ? <StudioBanner variant="warn">{schemaBanner}</StudioBanner> : null}
                                <p className="et-studio-muted et-studio-field__hint">
                                    Define fields for this world here, each character gets values under World fields
                                </p>
                                <SchemaEditor
                                    rows={schemaRows}
                                    onChange={(r) => { setSchemaRows(r); onDirtyChange?.(true); }}
                                    onJsonModeChange={(active) => {
                                        schemaJsonModeRef.current = active;
                                    }}
                                />
                            </section>
                    </>
                ) : null}
            </div>
            <div className="et-studio-editor__col et-studio-editor__col--fields">
                <div className="et-studio-editor__head">
                    <h2 className="et-studio-h2">World</h2>
                    {!isNewWorld ? (
                        <div className="et-studio-editor__head-actions">
                            <div className="et-studio-editor__head-primary-actions">
                                {worldId ? (
                                    <>
                                        <PrimaryButton
                                            type="button"
                                            className="et-studio-btn et-studio-btn--primary"
                                            disabled={saveState === 'saving'}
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
                                disabled={createBusy || !normalizeWorldSlug(worldSlugDraft)}
                                onClick={() => void createWorldBundle()}
                            >
                                {createBusy ? 'Creating…' : 'Create world'}
                            </PrimaryButton>
                        </div>
                    )}
                </div>
                {architectErr ? <StudioBanner variant="err">{architectErr}</StudioBanner> : null}
                {lintIssues.some((i) => i.severity === 'error') ? (
                    <StudioBanner variant="integrity">
                        {lintIssues.filter((i) => i.severity === 'error').length}
                        {' '}
                        integrity issue(s)
                        {lintIssues
                            .filter((i) => lintFixCodes.has(i.code))
                            .slice(0, 8)
                            .map((issue, idx) => (
                                <GhostButton
                                    key={`${issue.code}-${issue.technique_id || issue.item_id}-${idx}`}
                                    type="button"
                                    className="et-studio-lint-fix-btn"
                                    onClick={() => fixLintIssue(issue)}
                                >
                                    {lintFixLabel(issue)}
                                </GhostButton>
                            ))}
                    </StudioBanner>
                ) : null}
                {!isNewWorld && worldId ? (
                    <div className="et-studio-ready-strip">
                        <div className="et-studio-ready-strip__head">
                            <strong>Ready to play?</strong>
                            {typeof onPlayWorld === 'function' ? (
                                <PrimaryButton
                                    type="button"
                                    className="et-studio-btn et-studio-btn--primary et-studio-ready-strip__play"
                                    disabled={!canPlayWorld}
                                    onClick={() => onPlayWorld(worldId)}
                                >
                                    Play this world
                                </PrimaryButton>
                            ) : null}
                        </div>
                        <ul className="et-studio-ready-strip__list">
                            <li className={lore ? 'is-ok' : ''}>{lore ? '✓' : '○'} Lore layer on</li>
                            <li className={!lore || hasNceIndex ? (lore && !hasNceIndex ? '' : 'is-ok') : ''}>
                                {lore ? (hasNceIndex ? '✓' : '○') : '—'}
                                {' '}
                                NCE index
                                {lore && !hasNceIndex ? ' (add lore sections to build)' : ''}
                            </li>
                            <li className={inWorldChars.length ? 'is-ok' : ''}>
                                {inWorldChars.length ? '✓' : '○'}
                                {' '}
                                Cast linked (
                                {inWorldChars.length}
                                )
                            </li>
                            <li className={playerReady ? 'is-ok' : ''}>
                                {playerReady ? '✓' : '○'}
                                {' '}
                                Persona or cast PC available
                            </li>
                        </ul>
                    </div>
                ) : null}
                {jsonMode && !isNewWorld ? (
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
                <>
                <StudioPanelGroup title="World identity" flush>
                        {isNewWorld ? (
                            <label className="et-studio-field">
                                <span className="et-studio-field__l">World id</span>
                                <span className="et-studio-field__hint">e.g. my_story</span>
                                <input
                                    type="text"
                                    className="et-studio-input"
                                    placeholder="my_world"
                                    value={worldSlugDraft}
                                    onChange={(e) => setWorldSlugDraft(e.target.value)}
                                    autoComplete="off"
                                    spellCheck={false}
                                />
                                {normalizeWorldSlug(worldSlugDraft) ? (
                                    <span className="et-studio-field__hint">
                                        Saved as <code className="font-mono">{normalizeWorldSlug(worldSlugDraft)}</code>
                                    </span>
                                ) : null}
                            </label>
                        ) : null}

                        <CoverUpload
                            apiBase={apiBase}
                            worldId={worldId}
                            coverUrl={coverImage}
                            notify={notify}
                            disabled={isNewWorld || !worldId}
                            onCoverSaved={(url) => {
                                setCoverImage(url);
                                onDirtyChange?.(true);
                            }}
                        />

                        <label className="et-studio-field">
                            <span className="et-studio-field__l">Display name</span>
                            <input
                                type="text"
                                className="et-studio-input"
                                placeholder={isNewWorld ? normalizeWorldSlug(worldSlugDraft) || 'My world' : undefined}
                                value={displayName}
                                onChange={(e) => {
                                    setDisplayName(e.target.value);
                                    onDirtyChange?.(true);
                                }}
                                autoComplete="off"
                            />
                        </label>
                </StudioPanelGroup>
                {worldId ? (
                    <>
                <WorldLoreLayersPanel
                    sim={simulation}
                    onChange={(next) => { setSimulation(next); onDirtyChange?.(true); }}
                    showMechanics={mechanics}
                    showLore={lore}
                    onMechanicsChange={(v) => {
                        setMechanics(v);
                        onDirtyChange?.(true);
                    }}
                    onLoreChange={(v) => {
                        setLore(v);
                        onDirtyChange?.(true);
                    }}
                />
                <WorldSimulationPanel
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

                {lore ? (
                    <LocationsEditor
                        locations={locationRows}
                        onChange={(rows) => { setLocationRows(rows); onDirtyChange?.(true); }}
                    />
                ) : null}

                {lore ? (
                    <ScenariosEditor
                        scenarios={scenarioRows}
                        onChange={(rows) => { setScenarioRows(rows); onDirtyChange?.(true); }}
                    />
                ) : null}

                {lore ? (
                    <LoreSectionsEditor
                        sections={loreSections}
                        onChange={(rows) => { setLoreSections(rows); onDirtyChange?.(true); }}
                        onJsonModeChange={(active) => {
                            loreSectionsJsonModeRef.current = active;
                        }}
                    />
                ) : null}

                {lore ? (
                    <StudioPanelGroup
                        title="Entity triggers"
                        defaultOpen={false}
                        actions={<JsonToggleButton active={entityJsonMode} onClick={() => { void toggleEntityJson(); }} title="world_lore.json" />}
                    >
                        {entityJsonMode ? (
                            <JsonEditorPane
                                value={entityJsonText}
                                onChange={(e) => { setEntityJsonText(e.target.value); setEntityJsonErr(''); }}
                                error={entityJsonErr}
                                placeholder={WORLD_JSON_EXAMPLES.world_lore}
                            />
                        ) : (
                            <p className="et-studio-muted et-studio-field__hint">
                                Optional. NCE keys for proper nouns — e.g. &quot;ember market&quot; when you don&apos;t have a matching section id.
                            </p>
                        )}
                    </StudioPanelGroup>
                ) : null}

                <StudioPanelGroup
                    title="Narrator examples"
                    defaultOpen={false}
                    actions={<JsonToggleButton active={examplesJsonMode} onClick={() => { void toggleExamplesJson(); }} title="examples.json" />}
                >
                    {examplesJsonMode ? (
                        <JsonEditorPane
                            value={examplesJsonText}
                            onChange={(e) => { setExamplesJsonText(e.target.value); setExamplesJsonErr(''); }}
                            error={examplesJsonErr}
                            placeholder={WORLD_JSON_EXAMPLES.examples}
                        />
                    ) : (
                        <p className="et-studio-muted et-studio-field__hint">
                            Optional narrator tier few-shots. Per-character voice lives in each character&apos;s <strong>Example dialogue</strong>.
                        </p>
                    )}
                </StudioPanelGroup>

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
                        Create the world first.
                    </p>
                )}
                </>
                )}
            </div>
        </div>
    );
}
