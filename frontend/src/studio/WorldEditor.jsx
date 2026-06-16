import { useCallback, useEffect, useRef, useState } from 'react';
import GhostButton from '../components/ui/GhostButton';
import PrimaryButton from '../components/ui/PrimaryButton';
import InteractiveItem from '../components/ui/InteractiveItem';
import NarrativeSeed from './components/NarrativeSeed';
import SchemaEditor from './components/SchemaEditor';
import LoreSectionsEditor, { loreSectionsFromWorldRules } from './components/LoreSectionsEditor';
import WorldSimulationPanel, { WorldLoreLayersPanel, simulationFromConfig, configPatchFromSimulation } from './components/WorldSimulationPanel';
import ArchitectJsonImportBar, { JsonToggleButton, JsonEditorPane } from './components/JsonPasteImport';
import { STUDIO_TOOLBAR_BTN_CLASS } from './utils/studioToolbarButton';
import ArchitectPendingPanel from './components/ArchitectPendingPanel';
import StudioBanner from './components/StudioBanner';
import StudioPanelGroup from './components/StudioPanelGroup';
import {
    applyWorldDraftToSimulation,
    catalogLibraryEntriesFromJson,
    catalogProvisionListFromJson,
    isItemPatchPayload,
    isTechniquePatchPayload,
    loreSectionsFromAnalyst,
    loreSectionsFromJson,
    mergeLoreSectionRows,
    normalizeCharacterSchemaRows,
    normalizeItemSuggestion,
    normalizeTechniqueSuggestion,
    postWorldJsonLayer,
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
import LibraryRulesSection from '../components/library/LibraryRulesSection';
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
    onSelectPersonaInstance,
    libraryPersonas = [],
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
    const [personaInstances, setPersonaInstances] = useState([]);
    const [worldSlugDraft, setWorldSlugDraft] = useState('');
    const [createBusy, setCreateBusy] = useState(false);
    const [jsonMode, setJsonMode] = useState(false);
    const [jsonText, setJsonText] = useState('');
    const [jsonErr, setJsonErr] = useState('');
    const [simulation, setSimulation] = useState(() => simulationFromConfig({}));
    const [loreSections, setLoreSections] = useState([]);
    const [lintIssues, setLintIssues] = useState([]);
    const [lintBusy, setLintBusy] = useState(false);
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
        setWorldLoreData(d.world_lore && typeof d.world_lore === 'object' ? d.world_lore : {});
        setExamplesData(d.examples && typeof d.examples === 'object' ? d.examples : {});
        setTechniquePatches(d.technique_patches && typeof d.technique_patches === 'object' ? d.technique_patches : {});
        setItemPatches(d.item_patches && typeof d.item_patches === 'object' ? d.item_patches : {});
        try {
            const piR = await fetch(`${base}/api/studio/world/${encodeURIComponent(worldId)}/persona-instances`);
            const piData = piR.ok ? await piR.json() : {};
            setPersonaInstances(Array.isArray(piData.instances) ? piData.instances : []);
        } catch {
            setPersonaInstances([]);
        }
    }, [base, worldId]);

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

    const saveWorldMeta = async () => {
        if (!worldId) return false;
        await pushConfig(mechanics, lore);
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
            notify?.(await settingsRes.text() || 'Could not save world settings', 'error');
            return false;
        }
        const loreRes = await fetch(`${base}/api/studio/world/save`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
                world_id: worldId,
                lore_sections: loreSections.filter((s) => String(s.key || '').trim()),
                name: displayName || undefined,
                intro_message: introMessage,
            }),
        });
        if (!loreRes.ok) {
            notify?.(await loreRes.text() || 'Could not save lore', 'error');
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
                notify?.(await schemaRes.text() || 'Could not save character schema', 'error');
                return false;
            }
        }
        onDirtyChange?.(false);
        const pendingCount = pendingArchitectSections.length
            + schemaSuggest.length
            + techniqueSuggest.length
            + itemSuggest.length;
        if (pendingCount > 0) {
            notify?.(
                `World saved, ${pendingCount} Architect suggestion(s) still pending, accept or dismiss each when ready`,
                'info',
            );
        } else {
            notify?.('World saved', 'success');
        }
        await runLint(true);
        load();
        return true;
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

    const pushConfig = async (m, l) => {
        if (!worldId) return;
        await fetch(`${base}/api/studio/world/config`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ world_id: worldId, mechanics: m, lore: l }),
        });
        onDirtyChange?.(true);
    };

    const saveSchema = async () => {
        const res = await fetch(`${base}/api/studio/world/schema`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ world_id: worldId, character_schema: schemaRows.filter((r) => r.name?.trim()) }),
        });
        if (res.ok) {
            setSchemaBanner('Schema saved.');
            onSchemaSaved?.();
            setTimeout(() => setSchemaBanner(''), 8000);
        }
        onDirtyChange?.(true);
    };

    const saveTechniques = async () => {
        await fetch(`${base}/api/studio/world/techniques`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ world_id: worldId, techniques }),
        });
        onDirtyChange?.(true);
    };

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

    const handleProvisionPersona = async (personaId) => {
        const pid = String(personaId || '').trim();
        if (!pid || !worldId) return;
        try {
            const res = await fetch(`${base}/api/studio/persona/provision`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ world_id: worldId, persona_id: pid }),
            });
            if (!res.ok) {
                let detail = await res.text();
                try {
                    const parsed = JSON.parse(detail);
                    detail = parsed?.detail || detail;
                } catch { /* */ }
                notify?.(detail || 'Provision failed', 'error');
                return;
            }
            const label = (libraryPersonas || []).find((p) => p.char_id === pid)?.name || pid;
            notify?.(`Added ${label} to ${displayName || worldId}`, 'success');
            await load();
        } catch (e) {
            notify?.(String(e), 'error');
        }
    };

    const handleLinkCharacter = async (charId) => {
        const cid = String(charId || '').trim();
        if (!cid || !worldId) return;
        try {
            const res = await fetch(`${base}/api/studio/character/link`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({
                    world_id: worldId,
                    char_key: cid,
                }),
            });
            if (!res.ok) {
                const txt = await res.text();
                notify?.(txt || `Link failed (${res.status})`, 'error');
                return;
            }
            const d = await res.json();
            const label = (allCharacters || []).find((c) => c.char_id === cid)?.name || cid;
            notify?.(
                d.status === 'already_linked'
                    ? `${label} is already in this world`
                    : `Linked ${label} to ${displayName || worldId}`,
                'success',
            );
            load();
            onSchemaSaved?.();
            onDirtyChange?.(true);
        } catch (err) {
            notify?.(String(err?.message || err), 'error');
        }
    };

    const handleUnlink = async (cid) => {
        if (!confirm('Unlink from this world?')) return;
        try {
            const res = await fetch(`${base}/api/studio/character/unlink`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ world_id: worldId, char_key: cid }),
            });
            if (res.ok) {
                load();
                onSchemaSaved?.(); // refresh sidebar
            }
        } catch (err) {
            console.error('Failed to unlink:', err);
        }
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
                pushConfig(nextMech, true);
            } else if (draft.mechanics !== undefined || draft.lore !== undefined) {
                pushConfig(nextMech, sections.length ? true : nextLore);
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
                    `Architect: ${filled.join(', ')}. Review suggestions and the right column, then Save world.`,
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

    const ensureMechanicsEnabled = async () => {
        if (mechanicsRef.current) return;
        setMechanics(true);
        mechanicsRef.current = true;
        await pushConfig(true, loreRef.current);
    };

    const acceptArchitectSection = (section) => {
        setLoreSections((rows) => mergeLoreSectionRows(rows, [section]));
        setPendingArchitectSections((rows) => rows.filter((s) => s.key !== section.key || s.text !== section.text));
        if (!lore) {
            setLore(true);
            pushConfig(mechanics, true);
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
            pushConfig(mechanics, true);
        }
        onDirtyChange?.(true);
        notify?.('Added all suggested lore sections', 'success');
    };

    const registerLinkedTechnique = (created) => {
        setTechniqueIds((ids) => (ids.includes(created.id) ? ids : [...ids, created.id]));
        setTechniques((prev) => ({ ...prev, [created.id]: created }));
    };

    const registerLinkedItem = (created) => {
        setItemIds((ids) => (ids.includes(created.id) ? ids : [...ids, created.id]));
        setItems((prev) => ({ ...prev, [created.id]: created }));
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

    const acceptArchitectTechnique = async (suggestion, index) => {
        setApplyArchitectBusy(true);
        try {
            const { ok } = await provisionAssets({ techniques: [suggestion] });
            if (ok) {
                setTechniqueSuggest((rows) => rows.filter((_, j) => j !== index));
            }
        } finally {
            setApplyArchitectBusy(false);
        }
    };

    const acceptAllArchitectTechniques = async () => {
        if (!techniqueSuggest.length) return;
        setApplyArchitectBusy(true);
        try {
            const { ok, data } = await provisionAssets({ techniques: techniqueSuggest, silent: true });
            if (ok) {
                const createdNames = new Set((data?.created_techniques || []).map((t) => String(t.name || '').toLowerCase()));
                setTechniqueSuggest((rows) => rows.filter((t) => !createdNames.has(String(t.name || '').toLowerCase())));
                const count = (data?.created_techniques || []).length;
                if (count) notify?.(`Provisioned ${count} technique(s).`, 'success');
            }
        } finally {
            setApplyArchitectBusy(false);
        }
    };

    const acceptArchitectItem = async (suggestion, index) => {
        setApplyArchitectBusy(true);
        try {
            const { ok } = await provisionAssets({ items: [suggestion] });
            if (ok) {
                setItemSuggest((rows) => rows.filter((_, j) => j !== index));
            }
        } finally {
            setApplyArchitectBusy(false);
        }
    };

    const acceptAllArchitectItems = async () => {
        if (!itemSuggest.length) return;
        setApplyArchitectBusy(true);
        try {
            const { ok, data } = await provisionAssets({ items: itemSuggest, silent: true });
            if (ok) {
                const createdNames = new Set((data?.created_items || []).map((t) => String(t.name || '').toLowerCase()));
                setItemSuggest((rows) => rows.filter((t) => !createdNames.has(String(t.name || '').toLowerCase())));
                const count = (data?.created_items || []).length;
                if (count) notify?.(`Provisioned ${count} item(s).`, 'success');
            }
        } finally {
            setApplyArchitectBusy(false);
        }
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

    const personaIds = new Set(personaInstances.map((i) => i.char_id));
    const inWorldChars = worldCharIds
        .filter((cid) => !personaIds.has(cid))
        .map((cid) => {
        const found = (allCharacters || []).find((c) => c.char_id === cid);
        return found || { char_id: cid, name: cid };
    });

    const linkTechnique = async (technique) => {
        if (!technique?.id || techniqueIds.includes(technique.id)) return;
        try {
            const res = await fetch(`${base}/api/library/techniques/${encodeURIComponent(technique.id)}/link`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ world_id: worldId }),
            });
            if (!res.ok) return;
            registerLinkedTechnique(technique);
            onDirtyChange?.(true);
        } catch { /* */ }
    };

    const unlinkTechnique = async (tid) => {
        try {
            const res = await fetch(`${base}/api/library/techniques/${encodeURIComponent(tid)}/unlink`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ world_id: worldId }),
            });
            if (!res.ok) return;
            setTechniqueIds((ids) => ids.filter((id) => id !== tid));
            onDirtyChange?.(true);
        } catch { /* */ }
    };

    const linkItem = async (item) => {
        if (!item?.id || itemIds.includes(item.id)) return;
        try {
            const res = await fetch(`${base}/api/library/items/${encodeURIComponent(item.id)}/link`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ world_id: worldId }),
            });
            if (!res.ok) return;
            registerLinkedItem(item);
            onDirtyChange?.(true);
        } catch { /* */ }
    };

    const unlinkItem = async (iid) => {
        try {
            const res = await fetch(`${base}/api/library/items/${encodeURIComponent(iid)}/unlink`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ world_id: worldId }),
            });
            if (!res.ok) return;
            setItemIds((ids) => ids.filter((id) => id !== iid));
            onDirtyChange?.(true);
        } catch { /* */ }
    };

    const linkTrack = async (track) => {
        if (!track?.id || trackIds.includes(track.id)) return;
        try {
            const res = await fetch(`${base}/api/library/tracks/${encodeURIComponent(track.id)}/link`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ world_id: worldId }),
            });
            if (!res.ok) return;
            setTrackIds((ids) => [...ids, track.id]);
            setTracks((prev) => {
                const list = Array.isArray(prev) ? prev : [];
                return list.some((t) => t.id === track.id) ? list : [...list, track];
            });
            onDirtyChange?.(true);
        } catch { /* */ }
    };

    const mergeTechniquePatchesOnServer = async (parsed) => {
        const res = await fetch(`${base}/api/studio/world/technique-patches`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ world_id: worldId, patches: parsed }),
        });
        if (!res.ok) throw new Error(await res.text() || 'Patch save failed');
        const data = await res.json();
        await reloadCatalogFromServer();
        notify?.(`Technique patches: ${data.merged?.length ?? 0} updated`, 'success');
        onDirtyChange?.(true);
        return data;
    };

    const mergeItemPatchesOnServer = async (parsed) => {
        const res = await fetch(`${base}/api/studio/world/item-patches`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ world_id: worldId, patches: parsed }),
        });
        if (!res.ok) throw new Error(await res.text() || 'Patch save failed');
        const data = await res.json();
        await reloadCatalogFromServer();
        notify?.(`Item patches: ${data.merged?.length ?? 0} updated`, 'success');
        onDirtyChange?.(true);
        return data;
    };

    const applyTechniqueJsonImport = async (parsed) => {
        if (isTechniquePatchPayload(parsed)) {
            await mergeTechniquePatchesOnServer(parsed);
            return;
        }

        if (Array.isArray(parsed)) {
            const rows = catalogProvisionListFromJson(parsed, 'technique');
            if (!rows.length) throw new Error('No technique entries found in JSON array');
            const { ok, data } = await provisionAssets({ techniques: rows, silent: true });
            if (!ok && !(data?.errors || []).length) {
                throw new Error('Could not provision techniques from JSON');
            }
            if ((data?.errors || []).length && !(data?.created_techniques || []).length) {
                throw new Error(data.errors[0]?.error || 'Technique provision failed');
            }
            await reloadCatalogFromServer();
            const count = (data?.created_techniques || []).length;
            notify?.(
                count
                    ? `Provisioned ${count} technique(s) and linked to this world`
                    : `Techniques linked (${importSummary(data) || 'see errors'})`,
                count ? 'success' : 'warning',
            );
            return;
        }

        const entries = catalogLibraryEntriesFromJson(parsed);
        const ids = Object.keys(entries);
        if (!ids.length) throw new Error('No technique entries found — use patches, a catalog object, or an array of definitions');

        await ensureMechanicsEnabled();
        const importData = await postLibraryImport(base, 'techniques', entries);
        const linkData = await postBulkLink(base, 'techniques', worldId, ids);
        await reloadCatalogFromServer();
        onDirtyChange?.(true);
        notify?.(
            `Techniques: ${importSummary(importData)}; linked ${linkData?.linked?.length ?? ids.length}`,
            'success',
        );
    };

    const applyItemJsonImport = async (parsed) => {
        if (isItemPatchPayload(parsed)) {
            await mergeItemPatchesOnServer(parsed);
            return;
        }

        if (Array.isArray(parsed)) {
            const rows = catalogProvisionListFromJson(parsed, 'item');
            if (!rows.length) throw new Error('No item entries found in JSON array');
            const { ok, data } = await provisionAssets({ items: rows, silent: true });
            if (!ok && !(data?.errors || []).length) {
                throw new Error('Could not provision items from JSON');
            }
            if ((data?.errors || []).length && !(data?.created_items || []).length) {
                throw new Error(data.errors[0]?.error || 'Item provision failed');
            }
            await reloadCatalogFromServer();
            const count = (data?.created_items || []).length;
            notify?.(
                count
                    ? `Provisioned ${count} item(s) and linked to this world`
                    : `Items linked (${importSummary(data) || 'see errors'})`,
                count ? 'success' : 'warning',
            );
            return;
        }

        const entries = catalogLibraryEntriesFromJson(parsed);
        const ids = Object.keys(entries);
        if (!ids.length) throw new Error('No item entries found — use patches, a catalog object, or an array of definitions');

        await ensureMechanicsEnabled();
        const importData = await postLibraryImport(base, 'items', entries);
        const linkData = await postBulkLink(base, 'items', worldId, ids);
        await reloadCatalogFromServer();
        onDirtyChange?.(true);
        notify?.(
            `Items: ${importSummary(importData)}; linked ${linkData?.linked?.length ?? ids.length}`,
            'success',
        );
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

    const unlinkTrack = async (tid) => {
        try {
            const res = await fetch(`${base}/api/library/tracks/${encodeURIComponent(tid)}/unlink`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ world_id: worldId }),
            });
            if (!res.ok) return;
            setTrackIds((ids) => ids.filter((id) => id !== tid));
            onDirtyChange?.(true);
        } catch { /* */ }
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

    const enterWorldJson = async () => {
        if (!worldId) return;
        try {
            const r = await fetch(`${base}/api/studio/world/${encodeURIComponent(worldId)}`);
            const d = r.ok ? await r.json() : {};
            const loreObj = {};
            for (const row of loreSectionsFromWorldRules(d.world_rules || {})) {
                if (row.key) loreObj[row.key] = row.text;
            }
            setJsonText(jsonEditorValue(loreObj));
        } catch {
            setJsonText('');
        }
        setJsonErr('');
        setJsonMode(true);
    };

    const handleImportConfig = (parsed) => {
        const err = validateConfigImport(parsed);
        if (err) return err;
        if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed) || !Object.keys(parsed).length) {
            return null;
        }
        setSimulation(simulationFromConfig(parsed));
        if (parsed.world_name) setDisplayName(String(parsed.world_name));
        const nextMech = typeof parsed.mechanics === 'boolean' ? parsed.mechanics : mechanics;
        const nextLore = typeof parsed.lore === 'boolean' ? parsed.lore : lore;
        setMechanics(nextMech);
        setLore(nextLore);
        pushConfig(nextMech, nextLore);
        if (parsed.character_schema) {
            setSchemaRows(normalizeCharacterSchemaRows(parsed.character_schema));
        }
        onDirtyChange?.(true);
        return null;
    };

    const handleImportLore = (parsed) => {
        const err = validateLoreImport(parsed);
        if (err) return err;
        if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed) || !Object.keys(parsed).length) {
            return null;
        }
        if (typeof parsed.intro_message === 'string') {
            setIntroMessage(parsed.intro_message);
        }
        const rows = loreSectionsFromJson(parsed);
        if (rows.length) {
            if (!lore) {
                setLore(true);
                pushConfig(mechanics, true);
            }
            setLoreSections(rows);
            onDirtyChange?.(true);
        }
        return null;
    };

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

    const saveWorldLoreJson = async (parsed) => {
        await postWorldJsonLayer(base, 'world_lore', worldId, parsed);
        setWorldLoreData(parsed);
        notify?.('Entity triggers saved', 'success');
        onDirtyChange?.(true);
    };

    const saveExamplesJson = async (parsed) => {
        await postWorldJsonLayer(base, 'examples', worldId, parsed);
        setExamplesData(parsed);
        notify?.('Narrator examples saved', 'success');
        onDirtyChange?.(true);
    };

    const toggleEntityJson = async () => {
        if (entityJsonMode) {
            if (!entityJsonText.trim()) {
                setEntityJsonMode(false);
                return;
            }
            try {
                const parsed = JSON.parse(entityJsonText);
                await saveWorldLoreJson(parsed);
                setEntityJsonMode(false);
                setEntityJsonErr('');
            } catch (e) {
                setEntityJsonErr(e?.message || 'Invalid JSON');
            }
            return;
        }
        setEntityJsonText(jsonEditorValue(worldLoreData));
        setEntityJsonErr('');
        setEntityJsonMode(true);
    };

    const toggleExamplesJson = async () => {
        if (examplesJsonMode) {
            if (!examplesJsonText.trim()) {
                setExamplesJsonMode(false);
                return;
            }
            try {
                const parsed = JSON.parse(examplesJsonText);
                await saveExamplesJson(parsed);
                setExamplesJsonMode(false);
                setExamplesJsonErr('');
            } catch (e) {
                setExamplesJsonErr(e?.message || 'Invalid JSON');
            }
            return;
        }
        setExamplesJsonText(jsonEditorValue(examplesData));
        setExamplesJsonErr('');
        setExamplesJsonMode(true);
    };

    const toggleTechJson = async () => {
        if (techJsonMode) {
            if (!techJsonText.trim()) {
                setTechJsonMode(false);
                return;
            }
            try {
                const parsed = JSON.parse(techJsonText);
                await applyTechniqueJsonImport(parsed);
                setTechJsonMode(false);
                setTechJsonErr('');
            } catch (e) {
                setTechJsonErr(e?.message || 'Invalid JSON');
            }
            return;
        }
        setTechJsonText(jsonEditorValue(techniquePatches));
        setTechJsonErr('');
        setTechJsonMode(true);
    };

    const toggleItemJson = async () => {
        if (itemJsonMode) {
            if (!itemJsonText.trim()) {
                setItemJsonMode(false);
                return;
            }
            try {
                const parsed = JSON.parse(itemJsonText);
                await applyItemJsonImport(parsed);
                setItemJsonMode(false);
                setItemJsonErr('');
            } catch (e) {
                setItemJsonErr(e?.message || 'Invalid JSON');
            }
            return;
        }
        setItemJsonText(jsonEditorValue(itemPatches));
        setItemJsonErr('');
        setItemJsonMode(true);
    };

    const saveWorldJson = async () => {
        if (!jsonText.trim() || !worldId) return;
        let parsed;
        try {
            parsed = JSON.parse(jsonText);
        } catch (e) {
            setJsonErr(`Invalid JSON: ${e.message}`);
            return;
        }
        if (typeof parsed !== 'object' || Array.isArray(parsed)) {
            setJsonErr('Must be a JSON object: { "section_id": "prose..." }');
            return;
        }
        setJsonErr('');
        const chunks = Object.entries(parsed).map(([key, val]) => ({
            key,
            text: String(val || ''),
        }));
        try {
            const res = await fetch(`${base}/api/studio/world/save`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({
                    world_id: worldId,
                    lore_chunks: chunks,
                    name: displayName || undefined,
                    intro_message: introMessage,
                }),
            });
            if (!res.ok) {
                setJsonErr(await res.text());
                return;
            }
            notify?.('Lore saved from JSON', 'success');
            setJsonMode(false);
            onDirtyChange?.(false);
            load();
        } catch (e) {
            setJsonErr(String(e));
        }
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
                        <ArchitectJsonImportBar
                            items={[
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
                            ]}
                        />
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
                        <h3 className="et-studio-h3">Your persona in this world</h3>
                        <p className="et-studio-muted">
                            The player character for this world. Set up mechanics in the character editor.
                        </p>
                        {personaInstances.length === 0 ? (
                            <CustomSelect
                                className="mb-3"
                                value=""
                                placeholder="Add persona to world…"
                                options={(libraryPersonas || []).map((p) => ({
                                    label: p.name || p.char_id,
                                    value: p.char_id,
                                }))}
                                onChange={handleProvisionPersona}
                            />
                        ) : null}
                        <EtRowList>
                            {personaInstances.length === 0 ? (
                                <p className="et-studio-muted">No persona in this world yet.</p>
                            ) : (
                                personaInstances.map((inst) => (
                                    <EtRowItem key={inst.char_id}>
                                        <EtRow
                                            actions={(
                                                <>
                                                    <GhostButton
                                                        className="et-icon-action"
                                                        onClick={() => onSelectPersonaInstance?.(worldId, inst.char_id)}
                                                        title="Edit persona"
                                                        aria-label="Edit persona"
                                                    >
                                                        <Icons.Edit aria-hidden />
                                                    </GhostButton>
                                                    <GhostButton
                                                        className="et-icon-action et-icon-action--remove"
                                                        onClick={() => handleUnlink(inst.char_id)}
                                                        title="Remove persona from world"
                                                        aria-label="Remove persona from world"
                                                    >
                                                        <Icons.Trash aria-hidden />
                                                    </GhostButton>
                                                </>
                                            )}
                                        >
                                            <span className="et-row__title">{inst.name || inst.char_id}</span>
                                        </EtRow>
                                    </EtRowItem>
                                ))
                            )}
                        </EtRowList>
                    </section>
                ) : null}
                {worldId ? (
                    <section className="et-studio-section">
                        <h3 className="et-studio-h3">Characters in this world</h3>
                        <CustomSelect
                            className="mb-3"
                            value=""
                            placeholder="Link library character..."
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
                                                            onClick={() => handleUnlink(c.char_id)}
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
                                <SchemaEditor rows={schemaRows} onChange={(r) => { setSchemaRows(r); onDirtyChange?.(true); }} />
                                <PrimaryButton type="button" className="et-studio-btn" onClick={saveSchema}>
                                    Save schema
                                </PrimaryButton>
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
                                            onClick={() => (jsonMode ? setJsonMode(false) : enterWorldJson())}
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
                                <PrimaryButton
                                    type="button"
                                    className="et-studio-btn et-studio-btn--primary"
                                    onClick={() => (jsonMode ? saveWorldJson() : saveWorldMeta())}
                                >
                                    {jsonMode ? 'Save lore JSON' : 'Save world'}
                                </PrimaryButton>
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
                        integrity issue(s), check the character list or run Lint
                    </StudioBanner>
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
                        pushConfig(v, lore);
                    }}
                    onLoreChange={(v) => {
                        setLore(v);
                        pushConfig(mechanics, v);
                    }}
                />
                <StudioPanelGroup title="Hard rules" defaultOpen={false}>
                    <LibraryRulesSection
                        apiBase={apiBase}
                        title="World rules"
                        scope="world"
                        scopeKey={worldId}
                    />
                </StudioPanelGroup>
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
                />

                {lore ? (
                    <LoreSectionsEditor
                        sections={loreSections}
                        onChange={(rows) => { setLoreSections(rows); onDirtyChange?.(true); }}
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
