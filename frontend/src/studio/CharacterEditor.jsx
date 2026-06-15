import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import NarrativeSeed from './components/NarrativeSeed';
import PortraitUpload from './components/PortraitUpload';
import WorldFields from './components/WorldFields';
import RelationshipList from './components/RelationshipList';
import EntityCombobox from '../components/ui/EntityCombobox';
import CustomSelect from '../components/ui/CustomSelect';
import GhostButton from '../components/ui/GhostButton';
import PrimaryButton from '../components/ui/PrimaryButton';
import { Icons } from '../components/ui/Icons';
import { EtRow, EtRowItem, EtRowList } from '../components/ui/EtRow';
import LibraryRulesSection from '../components/library/LibraryRulesSection';
import StudioBanner from './components/StudioBanner';
import {
    buildCharacterExportDocument,
    buildCharacterSaveBody,
    buildPersonaInstanceSaveBody,
    mergeParsedIntoCharForm,
    unwrapImportedCharacterJson,
} from './utils/characterPayload';
import { emptyStartingScenarioRow } from './utils/startingScenarios';
import StudioPanelGroup from './components/StudioPanelGroup';
import ArchitectPendingPanel from './components/ArchitectPendingPanel';
import EditingContextSelect, { formatWorldLabel } from './components/EditingContextSelect';
import JsonPasteImport from './components/JsonPasteImport';
import { STUDIO_TOOLBAR_BTN_CLASS } from './utils/studioToolbarButton';
import {
    compileTechniqueDescription,
    normalizeItemSuggestion,
    normalizeTechniqueSuggestion,
} from './utils/worldImport';
import { useNotifications } from '../context/NotificationContext';

function slugify(name) {
    return (name || '')
        .trim()
        .toLowerCase()
        .replace(/[^a-z0-9]+/g, '_')
        .replace(/^_|_$/g, '') || 'character';
}

function titleCase(value) {
    return String(value || '')
        .trim()
        .split(/\s+/)
        .filter(Boolean)
        .map((part) => part.charAt(0).toUpperCase() + part.slice(1))
        .join(' ');
}

function splitSuggestionValues(value) {
    if (value == null) return [];
    const raw = String(value).trim();
    if (!raw) return [];
    return raw
        .split(/[\n,;|•]+|\s(?:and|&)\s/i)
        .map((x) => titleCase(x))
        .filter(Boolean);
}

function normalizeTechniqueSuggestions(items) {
    if (!Array.isArray(items)) return [];
    const out = [];
    const seen = new Set();
    for (const it of items) {
        for (const val of splitSuggestionValues(it)) {
            const key = val.toLowerCase();
            if (seen.has(key)) continue;
            seen.add(key);
            out.push(val);
        }
    }
    return out;
}

function normalizeInventorySuggestions(items) {
    if (!Array.isArray(items)) return [];
    const out = [];
    const seen = new Set();
    for (const it of items) {
        const base = typeof it === 'object' && it !== null ? (it.name || it.id || '') : it;
        for (const val of splitSuggestionValues(base)) {
            const key = val.toLowerCase();
            if (seen.has(key)) continue;
            seen.add(key);
            out.push(val);
        }
    }
    return out;
}

function stripPersistChar(c) {
    if (!c || typeof c !== 'object') return {};
    const { _base, ...rest } = c;
    return rest;
}

function emptyCharacter() {
    return {
        type: 'character',
        name: '',
        personality: '',
        psychology_and_rp: '',
        speech_style: '',
        appearance: '',
        background: '',
        combat_behavior: '',
        first_message: '',
        scenario: '',
        starting_scenarios: [],
        mes_example: '',
        portrait: '',
        world_fields: {},
        relationship_triples: [],
        base_techniques: [],
        goals: [],
        enemies: [],
        inventory: [],
        import_source: '',
        import_review_recommended: false,
        _base: null,
        _libraryBase: null,
    };
}

function resolveEditingContext(worldId, initialEditingWorld) {
    const init = String(initialEditingWorld || '').trim().toLowerCase();
    if (init && init !== 'standalone') return init;
    const w = String(worldId || '').trim().toLowerCase();
    if (w && w !== 'standalone') return w;
    return 'standalone';
}

export default function CharacterEditor({
    apiBase,
    worldId,
    charId,
    isNew,
    allWorlds,
    allCharacters,
    onDirtyChange,
    onSaved,
    defaultType = 'character',
    onRequestImport,
    onDeleted,
    onOpenCharacterDeploy,
    initialEditingWorld = null,
    lockEditingContext = false,
}) {
    const base = apiBase.replace(/\/$/, '');
    const { notify, confirm: modalConfirm } = useNotifications();
    const techScrollRef = useRef(null);
    const lastTechCount = useRef(0);
    const invScrollRef = useRef(null);
    const [adHocItem, setAdHocItem] = useState('');
    const [seed, setSeed] = useState('');
    const [char, setChar] = useState(emptyCharacter);
    const [editingContext, setEditingContext] = useState(
        () => resolveEditingContext(worldId, initialEditingWorld),
    );
    const [linkedWorlds, setLinkedWorlds] = useState([]);
    const [architectBusy, setArchitectBusy] = useState(false);
    const [architectBanner, setArchitectBanner] = useState('');
    const [architectErr, setArchitectErr] = useState('');
    const [saveState, setSaveState] = useState('');
    const [relSuggestions, setRelSuggestions] = useState([]);
    const [techSuggestions, setTechSuggestions] = useState([]);
    const [inventorySuggestions, setInventorySuggestions] = useState([]);
    const [techniqueSuggest, setTechniqueSuggest] = useState([]);
    const [itemSuggest, setItemSuggest] = useState([]);
    const [applyArchitectBusy, setApplyArchitectBusy] = useState(false);
    const [charLintIssues, setCharLintIssues] = useState([]);
    const [baselineSnap, setBaselineSnap] = useState(null);
    const [hydrating, setHydrating] = useState(false);
    const [jsonMode, setJsonMode] = useState(false);
    const [jsonText, setJsonText] = useState('');
    const [jsonErr, setJsonErr] = useState('');
    const [chatBusy, setChatBusy] = useState(false);
    const [linkMode, setLinkMode] = useState('missing');
    const [promoteBusy, setPromoteBusy] = useState(false);
    const [exportBusy, setExportBusy] = useState(false);
    const [importBusy, setImportBusy] = useState(false);
    const importFileRef = useRef(null);

    const isPersona = String(char.type || '').toLowerCase() === 'persona';
    const isGlobalContext = editingContext === 'standalone';
    const [liveConfig, setLiveConfig] = useState({ lore: false, character_schema: [] });

    useEffect(() => {
        let cancelled = false;
        (async () => {
            try {
                const r = await fetch(`${base}/api/world_config?world=${encodeURIComponent(editingContext)}`);
                const cfg = r.ok ? await r.json() : {};
                if (!cancelled) {
                    setLiveConfig({
                        lore: cfg.lore === true,
                        character_schema: Array.isArray(cfg.character_schema) ? cfg.character_schema : [],
                    });
                }
            } catch {
                if (!cancelled) setLiveConfig({ lore: false, character_schema: [] });
            }
        })();
        return () => {
            cancelled = true;
        };
    }, [base, editingContext]);

    const schemaDefs = useMemo(() => {
        const loreOn = liveConfig.lore === true;
        const rows = liveConfig.character_schema || [];
        return loreOn && rows.length ? rows : [];
    }, [liveConfig]);

    const loadForContext = useCallback(async (ctx) => {
        const ec = String(ctx || 'standalone').trim().toLowerCase() || 'standalone';
        if (!charId || isNew) {
            const empty = { ...emptyCharacter(), type: defaultType === 'persona' ? 'persona' : 'character' };
            setHydrating(false);
            setChar(empty);
            setEditingContext(ec);
            setLinkedWorlds([]);
            setSeed('');
            setRelSuggestions([]);
            setTechSuggestions([]);
            setInventorySuggestions([]);
            setBaselineSnap(JSON.stringify({ seed: '', editingContext: ec, char: stripPersistChar(empty) }));
            return;
        }
        setHydrating(true);
        try {
            let r = await fetch(
                `${base}/api/studio/character?world_id=${encodeURIComponent(ec)}&char_id=${encodeURIComponent(charId)}`,
            );
            const personaLike = defaultType === 'persona'
                || String(char.type || '').toLowerCase() === 'persona';
            if (r.status === 404 && ec !== 'standalone' && personaLike) {
                await fetch(`${base}/api/studio/persona/provision`, {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ world_id: ec, persona_id: charId }),
                });
                r = await fetch(
                    `${base}/api/studio/character?world_id=${encodeURIComponent(ec)}&char_id=${encodeURIComponent(charId)}`,
                );
            }
            if (!r.ok) {
                const empty = emptyCharacter();
                setChar(empty);
                setBaselineSnap(JSON.stringify({ seed: '', editingContext: ec, char: stripPersistChar(empty) }));
                return;
            }
            const d = await r.json();
            setLinkMode(String(d.link_mode || 'missing'));
            setLinkedWorlds(Array.isArray(d.linked_worlds) ? d.linked_worlds : []);

            let libraryBase = null;
            if (ec !== 'standalone') {
                const libR = await fetch(
                    `${base}/api/studio/character?world_id=standalone&char_id=${encodeURIComponent(charId)}`,
                );
                if (libR.ok) {
                    const libData = await libR.json();
                    libraryBase = libData?.character || null;
                }
            }

            const c = d.character || {};
            const rels = c.state?.relationships && typeof c.state.relationships === 'object' ? c.state.relationships : {};
            const triplesFromRels = Object.entries(rels).map(([object, predicate]) => ({
                predicate: String(predicate || ''),
                object: String(object || ''),
            }));
            const next = mergeParsedIntoCharForm(c, {
                type: c.type || 'character',
                relationship_triples:
                    Array.isArray(c.relationship_triples) && c.relationship_triples.length
                        ? c.relationship_triples.map((t) => ({ predicate: t.predicate || '', object: t.object || '' }))
                        : triplesFromRels,
                import_source: c.import_source || c.imported_from || c.meta_import_source || '',
                import_review_recommended: c.import_review_recommended === true,
                _base: c,
                _libraryBase: libraryBase || (ec === 'standalone' ? c : null),
            });
            setChar(next);
            setEditingContext(ec);
            setRelSuggestions([]);
            setTechSuggestions([]);
            setInventorySuggestions([]);
            setBaselineSnap(JSON.stringify({ seed: '', editingContext: ec, char: stripPersistChar(next) }));
        } finally {
            setHydrating(false);
        }
    }, [base, charId, isNew, defaultType]);

    useEffect(() => {
        const ec = resolveEditingContext(worldId, initialEditingWorld);
        setEditingContext(ec);
        setBaselineSnap(null);
        setHydrating(Boolean(charId && !isNew));
        void loadForContext(ec);
    }, [worldId, charId, isNew, initialEditingWorld, loadForContext]);

    const handleEditingContextChange = (newCtx) => {
        if (lockEditingContext) return;
        void loadForContext(newCtx);
    };

    const currentSnap = useMemo(
        () => JSON.stringify({ seed, editingContext, char: stripPersistChar(char) }),
        [char, seed, editingContext],
    );

    useEffect(() => {
        if (hydrating) return;
        if (baselineSnap === null) {
            onDirtyChange?.(false);
            return;
        }
        onDirtyChange?.(currentSnap !== baselineSnap);
    }, [hydrating, currentSnap, baselineSnap, onDirtyChange]);

    const isCardPortrait = Boolean(char.portrait && (char.portrait.startsWith('http') || char.portrait.startsWith('data:')));

    const mergeArchitect = (data) => {
        setChar((prev) => {
            const next = { ...prev };
            const keepBase = prev._base;
            const assign = (targetKey, srcKey = targetKey) => {
                const v = data?.[srcKey];
                if (v == null) return;
                next[targetKey] = typeof v === 'string' ? v : String(v);
            };
            assign('name');
            assign('personality');
            assign('speech_style', 'speaking_style');
            assign('background');
            if (data?.first_message != null) {
                next.first_message =
                    typeof data.first_message === 'string' ? data.first_message : String(data.first_message);
            }
            assign('mes_example', 'example_dialogue');

            const assignList = (targetKey, srcKey = targetKey) => {
                const raw = data?.[srcKey];
                if (!Array.isArray(raw)) return;
                next[targetKey] = raw
                    .map((x) => (typeof x === 'string' ? x.trim() : String(x || '').trim()))
                    .filter(Boolean);
            };
            assignList('goals');
            assignList('enemies');

            const wf = data.world_fields;
            if (wf && typeof wf === 'object' && !Array.isArray(wf)) {
                next.world_fields = { ...wf };
            }
            next._base = keepBase;
            return next;
        });
        const rel = data.suggested_relationships;
        setRelSuggestions(
            Array.isArray(rel)
                ? rel.map((r) => ({ predicate: r.predicate || '', object: r.object || '' }))
                : [],
        );
        const structuredTech = (data.suggested_techniques || [])
            .map(normalizeTechniqueSuggestion)
            .filter(Boolean);
        const structuredItems = (data.suggested_items || [])
            .map(normalizeItemSuggestion)
            .filter(Boolean);
        if (structuredTech.length) {
            setTechniqueSuggest(structuredTech);
            setTechSuggestions([]);
        } else {
            setTechniqueSuggest([]);
            setTechSuggestions(normalizeTechniqueSuggestions(data?.base_techniques));
        }
        if (structuredItems.length) {
            setItemSuggest(structuredItems);
            setInventorySuggestions([]);
        } else {
            setItemSuggest([]);
            setInventorySuggestions(normalizeInventorySuggestions(data?.inventory));
        }
    };

    const addTechniqueToChar = (techId) => {
        if (!techId) return;
        setChar((c) => {
            const exists = (c.base_techniques || []).some(
                (x) => String(x).toLowerCase() === String(techId).toLowerCase(),
            );
            if (exists) return c;
            return { ...c, base_techniques: [...(c.base_techniques || []), techId] };
        });
        onDirtyChange?.(true);
    };

    const addItemToChar = (itemRow) => {
        const id = itemRow?.id || itemRow?.name;
        if (!id) return;
        setChar((c) => {
            const inv = c.inventory || [];
            const exists = inv.some((x) => {
                const label = typeof x === 'string' ? x : (x?.id || x?.name || '');
                return String(label).toLowerCase() === String(id).toLowerCase();
            });
            if (exists) return c;
            return {
                ...c,
                inventory: [...inv, {
                    id: itemRow.id || id,
                    name: itemRow.name || id,
                    qty: itemRow.default_qty || 1,
                }],
            };
        });
        onDirtyChange?.(true);
    };

    const createLibraryTechnique = async (suggestion) => {
        const row = normalizeTechniqueSuggestion(suggestion);
        if (!row) return null;
        const res = await fetch(`${base}/api/library/techniques`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
                name: row.name,
                description: compileTechniqueDescription(row),
                cost: row.cost || '',
                requirements: row.requirements || '',
                tags: row.tags || [],
            }),
        });
        if (!res.ok) return null;
        try {
            return await res.json();
        } catch {
            return null;
        }
    };

    const createLibraryItem = async (suggestion) => {
        const row = normalizeItemSuggestion(suggestion);
        if (!row) return null;
        const res = await fetch(`${base}/api/library/items`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
                name: row.name,
                description: row.description || '',
                prompt_blurb: row.prompt_blurb || row.name,
                slot: row.slot || '',
                effects: row.effects || '',
                tags: row.tags || [],
                stackable: row.stackable !== false,
                default_qty: row.default_qty || 1,
            }),
        });
        if (!res.ok) return null;
        try {
            return await res.json();
        } catch {
            return null;
        }
    };

    const provisionCharacterAssets = async ({ techniques = [], items = [], silent = false } = {}) => {
        const techRows = techniques.map(normalizeTechniqueSuggestion).filter(Boolean);
        const itemRows = items.map(normalizeItemSuggestion).filter(Boolean);
        if (!techRows.length && !itemRows.length) return { ok: false, createdTech: [], createdItems: [] };

        const createdTech = [];
        const createdItems = [];

        if (editingContext !== 'standalone') {
            const res = await fetch(`${base}/api/studio/provision_assets`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({
                    world_id: editingContext,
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
                if (!silent) notify(data.detail || data.error || 'Could not provision assets', 'error');
                return { ok: false, createdTech, createdItems };
            }
            for (const t of data.created_techniques || []) {
                createdTech.push(t);
                addTechniqueToChar(t.id);
            }
            for (const it of data.created_items || []) {
                createdItems.push(it);
                addItemToChar(it);
            }
            if (!silent) {
                notify(
                    `Provisioned ${createdTech.length} technique(s) and ${createdItems.length} item(s).`,
                    'success',
                );
            }
            return { ok: true, createdTech, createdItems };
        }

        for (const row of techRows) {
            const created = await createLibraryTechnique(row);
            if (created?.id) {
                createdTech.push(created);
                addTechniqueToChar(created.id);
            }
        }
        for (const row of itemRows) {
            const created = await createLibraryItem(row);
            if (created?.id) {
                createdItems.push(created);
                addItemToChar(created);
            }
        }
        if (!silent && (createdTech.length || createdItems.length)) {
            notify(
                `Added ${createdTech.length} technique(s) and ${createdItems.length} item(s) to library.`,
                'success',
            );
        }
        return { ok: createdTech.length > 0 || createdItems.length > 0, createdTech, createdItems };
    };

    const acceptArchitectTechnique = async (suggestion, index) => {
        setApplyArchitectBusy(true);
        try {
            const { ok } = await provisionCharacterAssets({ techniques: [suggestion], silent: true });
            if (ok) {
                setTechniqueSuggest((rows) => rows.filter((_, i) => i !== index));
                notify?.('Technique provisioned and linked to character.', 'success');
            } else {
                notify?.('Could not provision technique.', 'error');
            }
        } finally {
            setApplyArchitectBusy(false);
        }
    };

    const acceptAllArchitectTechniques = async () => {
        if (!techniqueSuggest.length) return;
        setApplyArchitectBusy(true);
        try {
            const { ok, createdTech } = await provisionCharacterAssets({ techniques: techniqueSuggest, silent: true });
            if (ok) {
                const createdNames = new Set((createdTech || []).map((t) => String(t.name || '').toLowerCase()));
                setTechniqueSuggest((rows) => rows.filter((t) => !createdNames.has(String(t.name || '').toLowerCase())));
                notify?.(`Provisioned ${createdTech.length} technique(s).`, 'success');
            }
        } finally {
            setApplyArchitectBusy(false);
        }
    };

    const acceptArchitectItem = async (suggestion, index) => {
        setApplyArchitectBusy(true);
        try {
            const { ok } = await provisionCharacterAssets({ items: [suggestion], silent: true });
            if (ok) {
                setItemSuggest((rows) => rows.filter((_, i) => i !== index));
                notify?.('Item provisioned and added to inventory.', 'success');
            } else {
                notify?.('Could not provision item.', 'error');
            }
        } finally {
            setApplyArchitectBusy(false);
        }
    };

    const acceptAllArchitectItems = async () => {
        if (!itemSuggest.length) return;
        setApplyArchitectBusy(true);
        try {
            const { ok, createdItems } = await provisionCharacterAssets({ items: itemSuggest, silent: true });
            if (ok) {
                const createdNames = new Set((createdItems || []).map((t) => String(t.name || '').toLowerCase()));
                setItemSuggest((rows) => rows.filter((t) => !createdNames.has(String(t.name || '').toLowerCase())));
                notify?.(`Provisioned ${createdItems.length} item(s).`, 'success');
            }
        } finally {
            setApplyArchitectBusy(false);
        }
    };

    const runCharLint = useCallback(async () => {
        if (!editingContext || editingContext === 'standalone' || !charId) {
            setCharLintIssues([]);
            return;
        }
        try {
            const r = await fetch(`${base}/api/studio/world/${encodeURIComponent(editingContext)}/lint`);
            if (!r.ok) return;
            const data = await r.json();
            const mine = (data.issues || []).filter((i) => i.char_id === charId);
            setCharLintIssues(mine);
        } catch {
            setCharLintIssues([]);
        }
    }, [base, editingContext, charId]);

    useEffect(() => {
        void runCharLint();
    }, [runCharLint]);

    const runArchitect = async () => {
        setArchitectErr('');
        setArchitectBanner('');
        setArchitectBusy(true);
        try {
            const schema_fields = schemaDefs.map((s) => s.name).filter(Boolean);
            const res = await fetch(`${base}/api/studio/analyst/character`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({
                    seed,
                    world_id: editingContext === 'standalone' ? null : editingContext,
                    schema_fields,
                }),
            });
            if (!res.ok) {
                const t = await res.text();
                setArchitectErr(t || 'Architect failed');
                return;
            }
            const data = await res.json();
            mergeArchitect(data);
            const hasAssetSuggestions = Boolean(
                (data.suggested_techniques || []).length
                || (data.suggested_items || []).length
                || (data.base_techniques || []).length
                || (data.inventory || []).length,
            );
            setArchitectBanner(
                hasAssetSuggestions
                    ? 'Architect complete. Review asset suggestions below, then save.'
                    : 'Architect complete. Review and save.',
            );
            setTimeout(() => setArchitectBanner(''), 5000);
        } catch (e) {
            setArchitectErr(String(e));
        } finally {
            setArchitectBusy(false);
        }
    };

    const otherNames = useMemo(() => {
        const names = (allCharacters || [])
            .filter((c) => c.world_id === editingContext && c.char_id !== charId)
            .map((c) => c.name)
            .filter(Boolean);
        return [...new Set(names)];
    }, [allCharacters, editingContext, charId]);

    const buildPayload = () => {
        const key = slugify(char.name);
        if (isPersona && editingContext !== 'standalone') {
            const body = buildPersonaInstanceSaveBody(char, char._libraryBase || {});
            return { key, body };
        }
        const body = buildCharacterSaveBody(char, {
            isPersona: isPersona && editingContext === 'standalone',
        });
        return { key, body };
    };

    const applyImportedCharacter = useCallback((parsed) => {
        const { body, editingContext: importedCtx } = unwrapImportedCharacterJson(parsed);
        setChar((prev) => mergeParsedIntoCharForm(body, prev));
        const ctx = importedCtx ? String(importedCtx).trim().toLowerCase() : null;
        if (ctx && ctx !== 'standalone' && !lockEditingContext) {
            setEditingContext(ctx);
        }
        onDirtyChange?.(true);
        notify?.('Character JSON loaded into form. Review and save.', 'success');
    }, [lockEditingContext, notify, onDirtyChange]);

    const handleExportCharacter = async () => {
        if (exportBusy || hydrating) return;
        if (!char.name.trim()) {
            notify?.('Name required before export', 'error');
            return;
        }
        setExportBusy(true);
        try {
            const { key, body } = buildPayload();
            const doc = buildCharacterExportDocument({
                charId: isNew ? key : charId,
                editingContext,
                body,
            });
            const filename = `${(isNew ? key : charId) || 'character'}.json`;
            const blob = new Blob([JSON.stringify(doc, null, 2)], { type: 'application/json' });
            const url = URL.createObjectURL(blob);
            const a = document.createElement('a');
            a.href = url;
            a.download = filename;
            a.click();
            URL.revokeObjectURL(url);
            notify?.('Character exported', 'success');
        } catch (e) {
            notify?.(String(e?.message || e), 'error');
        } finally {
            setExportBusy(false);
        }
    };

    const handleImportCharacterFile = async (file) => {
        if (!file || importBusy) return;
        setImportBusy(true);
        try {
            const text = await file.text();
            const parsed = JSON.parse(text);
            await applyImportedCharacter(parsed);
        } catch (e) {
            notify?.(e?.message || String(e) || 'Import failed', 'error');
        } finally {
            setImportBusy(false);
            if (importFileRef.current) importFileRef.current.value = '';
        }
    };

    useEffect(() => {
        const count = (char.base_techniques || []).length;
        if (count > lastTechCount.current && techScrollRef.current) {
            techScrollRef.current.scrollTo({
                top: techScrollRef.current.scrollHeight,
                behavior: 'smooth'
            });
        }
        lastTechCount.current = count;
    }, [char.base_techniques?.length]);

    const deleteCharacterRequest = async (scopeWorld, resolve) => {
        const res = await fetch(`${base}/api/studio/character/delete`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
                world_id: scopeWorld,
                char_key: charId,
                ...(resolve ? { resolve } : {}),
            }),
        });
        const txt = await res.text();
        let data = {};
        try {
            data = JSON.parse(txt);
        } catch {
            data = { detail: txt };
        }
        return { res, data, txt };
    };

    const handleDeleteCharacter = async () => {
        if (isNew || !charId) return;
        const scopeWorld = editingContext;
        const isLibrary = !scopeWorld || scopeWorld === 'standalone';
        const ok = await modalConfirm({
            title: isLibrary ? 'Delete character' : 'Remove from world',
            message: isLibrary
                ? `Delete "${char.name || charId}" from the library?`
                : `Remove "${char.name || charId}" from "${scopeWorld}"? Library copy stays.`,
            confirmText: isLibrary ? 'Delete' : 'Remove',
            type: 'danger',
        });
        if (!ok) return;
        try {
            let { res, data, txt } = await deleteCharacterRequest(scopeWorld);
            if (data?.status === 'needs_resolve' && Array.isArray(data.links) && data.links.length) {
                const worlds = data.links.map((l) => l.world_id).filter(Boolean).join(', ');
                const purge = await modalConfirm({
                    title: 'Linked in other worlds',
                    message: `"${char.name || charId}" is linked in: ${worlds}. Purge those world copies, or decouple (freeze merged state locally)?`,
                    confirmText: 'Purge world copies',
                    cancelText: 'Decouple & delete library',
                    type: 'danger',
                });
                const resolve = purge ? 'purge' : 'decouple';
                ({ res, data, txt } = await deleteCharacterRequest(scopeWorld, resolve));
            }
            if (!res.ok) {
                notify(data?.detail || txt || `Delete failed (${res.status})`, 'error');
                return;
            }
            notify(isLibrary ? 'Character deleted' : 'Removed from world', 'success');
            onDeleted?.();
        } catch (e) {
            notify(String(e), 'error');
        }
    };

    const handlePromoteToLibrary = async () => {
        if (isNew || !charId || editingContext === 'standalone') return;
        const ok = await modalConfirm({
            title: 'Promote to library',
            message: `Save "${char.name || charId}" as a new global library card from this world's merged state?`,
            confirmText: 'Promote',
        });
        if (!ok) return;
        setPromoteBusy(true);
        try {
            const res = await fetch(`${base}/api/studio/character/promote`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ world_id: editingContext, char_key: charId }),
            });
            const txt = await res.text();
            let data = {};
            try {
                data = JSON.parse(txt);
            } catch {
                data = {};
            }
            if (!res.ok) {
                notify(data?.detail || txt || 'Promote failed', 'error');
                return;
            }
            notify(`Promoted as "${data.char_id || 'library card'}"`, 'success');
            onSaved?.({ worldId: 'standalone', charKey: data.char_id, isNew: true });
        } catch (e) {
            notify(String(e), 'error');
        } finally {
            setPromoteBusy(false);
        }
    };

    const persistCharacter = async () => {
        if (!char.name.trim()) return false;
        setSaveState('saving');
        try {
            const { key, body } = buildPayload();
            const saveKey = isNew ? key : charId;

            if (isNew && !isPersona && editingContext !== 'standalone') {
                const libRes = await fetch(`${base}/api/studio/character/save`, {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({
                        world_id: 'standalone',
                        char_key: saveKey,
                        character: body,
                        persist_semantic: true,
                        is_override: false,
                    }),
                });
                if (!libRes.ok) {
                    const t = await libRes.text();
                    setSaveState(`err:${t}`);
                    return false;
                }
                const linkRes = await fetch(`${base}/api/studio/character/link`, {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({
                        world_id: editingContext,
                        char_key: saveKey,
                    }),
                });
                if (!linkRes.ok) {
                    const t = await linkRes.text();
                    setSaveState(`err:${t}`);
                    return false;
                }
                setSaveState('ok');
                setBaselineSnap(currentSnap);
                onDirtyChange?.(false);
                onSaved?.({ worldId: editingContext, charKey: saveKey, isNew: true });
                notify(`Character saved to library and linked to ${editingContext}`, 'success');
                setTimeout(() => setSaveState(''), 2000);
                return true;
            }

            const res = await fetch(`${base}/api/studio/character/save`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({
                    world_id: editingContext,
                    char_key: saveKey,
                    character: body,
                    persist_semantic: true,
                    is_override: false,
                }),
            });
            if (!res.ok) {
                const t = await res.text();
                setSaveState(`err:${t}`);
                return false;
            }
            if (editingContext !== 'standalone') {
                setLinkMode(linkMode === 'override' ? 'override' : 'patch');
            }
            setSaveState('ok');
            setBaselineSnap(currentSnap);
            onDirtyChange?.(false);
            onSaved?.({ worldId: editingContext, charKey: saveKey, isNew });
            notify(
                isPersona ? 'Persona saved' : isNew ? 'Character created' : 'Character saved',
                'success',
            );
            setTimeout(() => setSaveState(''), 2000);
            return true;
        } catch (e) {
            setSaveState(`err:${e}`);
            return false;
        }
    };

    const save = async () => {
        await persistCharacter();
    };

    const isDirty = baselineSnap !== null && currentSnap !== baselineSnap;
    const canOpenCharacterDeploy = Boolean(
        onOpenCharacterDeploy && !isPersona && !isNew && charId && char.name.trim(),
    );

    const handleOpenCharacterDeploy = async () => {
        if (!canOpenCharacterDeploy || hydrating || jsonMode) return;
        setChatBusy(true);
        try {
            if (isDirty) {
                const saved = await persistCharacter();
                if (!saved) {
                    notify('Save the character before starting chat.', 'error');
                    return;
                }
            }
            onOpenCharacterDeploy({
                worldId: editingContext,
                charId,
                charName: char.name,
                portrait: char.portrait,
            });
        } catch (e) {
            notify(String(e?.message || e), 'error');
        } finally {
            setChatBusy(false);
        }
    };

    const charKeyForPortrait = isNew ? slugify(char.name) || 'draft' : charId;

    const parseJsonEditorText = (text) => {
        return JSON.parse(text);
    };

    const enterJsonMode = async () => {
        const { body } = buildPayload();
        setJsonText(JSON.stringify(body, null, 2));
        setJsonErr('');
        setJsonMode(true);
    };

    const exitJsonMode = () => {
        if (!jsonText.trim()) {
            setJsonMode(false);
            return;
        }
        try {
            const parsed = parseJsonEditorText(jsonText);
            setChar((prev) => mergeParsedIntoCharForm(parsed, prev));
            setJsonErr('');
            setJsonMode(false);
        } catch (e) {
            setJsonErr(`Invalid JSON: ${e.message}`);
        }
    };

    const saveFromJson = async () => {
        if (!jsonText.trim()) return;
        setJsonErr('');
        setSaveState('saving');
        try {
            const parsed = parseJsonEditorText(jsonText);
            if (!parsed?.name) throw new Error('Paste needs a name field.');
            const saveKey = isNew ? slugify(parsed.name) : charId;

            if (isNew && !isPersona && editingContext !== 'standalone') {
                const libRes = await fetch(`${base}/api/studio/character/save`, {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({
                        world_id: 'standalone',
                        char_key: saveKey,
                        character: parsed,
                        persist_semantic: true,
                        is_override: false,
                    }),
                });
                if (!libRes.ok) throw new Error(await libRes.text());
                const linkRes = await fetch(`${base}/api/studio/character/link`, {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ world_id: editingContext, char_key: saveKey }),
                });
                if (!linkRes.ok) throw new Error(await linkRes.text());
            } else {
                const res = await fetch(`${base}/api/studio/character/save`, {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({
                        world_id: editingContext,
                        char_key: saveKey,
                        character: parsed,
                        persist_semantic: true,
                        is_override: false,
                    }),
                });
                if (!res.ok) throw new Error(await res.text());
            }

            setSaveState('ok');
            setBaselineSnap(currentSnap);
            onDirtyChange?.(false);
            onSaved?.({ worldId: editingContext, charKey: saveKey, isNew });
            notify(
                isPersona ? 'Persona saved' : isNew ? 'Character created' : 'Character saved',
                'success',
            );
            setTimeout(() => setSaveState(''), 2000);
        } catch (e) {
            setSaveState(`err:${e}`);
        }
    };

    return (
        <div className="et-studio-editor et-studio-editor--char">
            <div className="et-studio-editor__col et-studio-editor__col--seed">
                {!isNew && charId ? (
                    <div className="et-studio-context-head">
                        <EditingContextSelect
                            value={editingContext}
                            onChange={handleEditingContextChange}
                            linkedWorlds={linkedWorlds}
                            allWorlds={allWorlds}
                            locked={lockEditingContext}
                        />
                        {editingContext !== 'standalone' ? (
                            <StudioBanner variant="info" className="et-studio-context-hint">
                                <strong>{formatWorldLabel(editingContext)}</strong>
                                {' — '}
                                {isPersona
                                    ? 'Identity saves to library; mechanics save as a world patch.'
                                    : 'Edits save as a local patch; the global library card stays unchanged.'}
                                {linkMode === 'override' ? ' Full world override.' : ''}
                            </StudioBanner>
                        ) : null}
                    </div>
                ) : null}
                <NarrativeSeed
                    label="Narrative seed"
                    value={seed}
                    onChange={setSeed}
                    onRunArchitect={runArchitect}
                    architectBusy={architectBusy}
                >
                    <div className="et-studio-json-imports et-studio-json-imports--under-architect">
                        <div className="et-studio-json-imports__row">
                            <JsonPasteImport
                                label="Import character JSON"
                                panelTitle="Import character JSON"
                                hint="Loads into the form without saving. Supports raw character objects or .etchr exports."
                                placeholder={'{\n  "name": "Character",\n  "personality": "...",\n  "speech_style": "..."\n}'}
                                applyLabel="Load into form"
                                busy={importBusy}
                                onApply={applyImportedCharacter}
                            />
                        </div>
                    </div>
                </NarrativeSeed>
                {!isGlobalContext && (techniqueSuggest.length > 0 || itemSuggest.length > 0) ? (
                    <ArchitectPendingPanel
                        techniqueSuggest={techniqueSuggest}
                        itemSuggest={itemSuggest}
                        formFilled
                        provisionHint="Creates library entries and adds them to this character"
                        acceptBusy={applyArchitectBusy}
                        onAcceptTechnique={acceptArchitectTechnique}
                        onAcceptAllTechniques={acceptAllArchitectTechniques}
                        onDismissTechnique={(i) => setTechniqueSuggest((x) => x.filter((_, j) => j !== i))}
                        onAcceptItem={acceptArchitectItem}
                        onAcceptAllItems={acceptAllArchitectItems}
                        onDismissItem={(i) => setItemSuggest((x) => x.filter((_, j) => j !== i))}
                        onDismissAll={() => {
                            setTechniqueSuggest([]);
                            setItemSuggest([]);
                        }}
                    />
                ) : null}
                <RelationshipList
                    subjectName={char.name}
                    triples={char.relationship_triples}
                    onChange={(triples) => setChar((c) => ({ ...c, relationship_triples: triples }))}
                    suggestionChips={relSuggestions}
                    onAddSuggestion={(s) => {
                        setChar((c) => ({
                            ...c,
                            relationship_triples: [...c.relationship_triples, { predicate: s.predicate, object: s.object }],
                        }));
                        setRelSuggestions((prev) => prev.filter((x) => x !== s));
                    }}
                    onDismissSuggestion={(i) => setRelSuggestions((prev) => prev.filter((_, j) => j !== i))}
                    otherNames={otherNames}
                />
                {!isGlobalContext ? (
                    <>
                        <section className="et-studio-section">
                            <h3 className="et-studio-h3">Vitals</h3>
                            <div className="et-studio-grid et-studio-grid--2">
                                {['hp', 'max_hp', 'energy', 'max_energy'].map((key) => (
                                    <label key={key} className="et-studio-field">
                                        <span className="et-studio-field__l">{key}</span>
                                        <input
                                            type="number"
                                            className="et-studio-input"
                                            value={char.state?.stats?.[key] ?? ''}
                                            onChange={(e) => {
                                                const v = e.target.value === '' ? '' : Number(e.target.value);
                                                setChar((c) => ({
                                                    ...c,
                                                    state: {
                                                        ...(c.state || {}),
                                                        stats: { ...(c.state?.stats || {}), [key]: v },
                                                    },
                                                }));
                                            }}
                                        />
                                    </label>
                                ))}
                            </div>
                        </section>
                        <section className="et-studio-section">
                            <h3 className="et-studio-h3">Techniques</h3>
                            {techSuggestions.length ? (
                                <div className="et-studio-chips">
                                    {techSuggestions.map((tid, i) => (
                                        <div key={`${tid}-${i}`} className="et-studio-chip">
                                            <span>{tid}</span>
                                            <GhostButton
                                                type="button"
                                                className="et-studio-chip__btn et-btn--icon"
                                                onClick={() => {
                                                    setChar((c) => {
                                                        const exists = (c.base_techniques || []).some(
                                                            (x) => String(x).toLowerCase() === String(tid).toLowerCase(),
                                                        );
                                                        if (exists) return c;
                                                        return { ...c, base_techniques: [...(c.base_techniques || []), tid] };
                                                    });
                                                    setTechSuggestions((prev) => prev.filter((x) => x !== tid));
                                                }}
                                                title="Add technique"
                                                aria-label="Add technique"
                                            >
                                                <Icons.Plus className="et-studio-chip__icon" aria-hidden />
                                            </GhostButton>
                                            <GhostButton
                                                type="button"
                                                className="et-studio-chip__x et-btn--icon"
                                                onClick={() => setTechSuggestions((prev) => prev.filter((x) => x !== tid))}
                                                title="Dismiss"
                                                aria-label="Dismiss suggestion"
                                            >
                                                <Icons.X className="et-studio-chip__icon" aria-hidden />
                                            </GhostButton>
                                        </div>
                                    ))}
                                </div>
                            ) : null}
                            <EntityCombobox
                                apiBase={apiBase}
                                endpoint="/api/library/techniques"
                                placeholder="Search library to link technique..."
                                upwards
                                onSelect={(t) => {
                                    if (!char.base_techniques?.includes(t.id)) {
                                        setChar((c) => ({ ...c, base_techniques: [...(c.base_techniques || []), t.id] }));
                                    }
                                }}
                                onCreatenew={() => window.dispatchEvent(new CustomEvent('forge', { detail: 'technique' }))}
                            />
                            <div ref={techScrollRef} className="et-studio-nav-scroll et-studio-nav-scroll--sm">
                                <EtRowList>
                                    {(char.base_techniques || []).map((tid) => (
                                        <EtRowItem key={tid}>
                                            <EtRow
                                                size="sm"
                                                actions={(
                                                    <GhostButton
                                                        type="button"
                                                        className="et-icon-action et-icon-action--remove"
                                                        onClick={() => setChar((c) => ({
                                                            ...c,
                                                            base_techniques: (c.base_techniques || []).filter(x => x !== tid),
                                                        }))}
                                                        title="Remove technique"
                                                        aria-label="Remove technique"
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

                        <section className="et-studio-section">
                            <h3 className="et-studio-h3">Starting inventory</h3>
                            {inventorySuggestions.length ? (
                                <div className="et-studio-chips">
                                    {inventorySuggestions.map((item, i) => (
                                        <div key={`${item}-${i}`} className="et-studio-chip">
                                            <span>{item}</span>
                                            <GhostButton
                                                type="button"
                                                className="et-studio-chip__btn et-btn--icon"
                                                onClick={() => {
                                                    setChar((c) => {
                                                        const inv = c.inventory || [];
                                                        const exists = inv.some((x) => {
                                                            const label = typeof x === 'string'
                                                                ? x
                                                                : (x?.name || x?.id || '');
                                                            return String(label).toLowerCase() === String(item).toLowerCase();
                                                        });
                                                        if (exists) return c;
                                                        return { ...c, inventory: [...inv, item] };
                                                    });
                                                    setInventorySuggestions((prev) => prev.filter((x) => x !== item));
                                                }}
                                                title="Add item"
                                                aria-label="Add item"
                                            >
                                                <Icons.Plus className="et-studio-chip__icon" aria-hidden />
                                            </GhostButton>
                                            <GhostButton
                                                type="button"
                                                className="et-studio-chip__x et-btn--icon"
                                                onClick={() => setInventorySuggestions((prev) => prev.filter((x) => x !== item))}
                                                title="Dismiss"
                                                aria-label="Dismiss suggestion"
                                            >
                                                <Icons.X className="et-studio-chip__icon" aria-hidden />
                                            </GhostButton>
                                        </div>
                                    ))}
                                </div>
                            ) : null}
                            <EntityCombobox
                                apiBase={apiBase}
                                endpoint="/api/library/items"
                                placeholder="Search items…"
                                upwards
                                onSelect={(it) => {
                                    const inv = char.inventory || [];
                                    if (inv.some((x) => typeof x === 'object' && x?.id === it.id)) return;
                                    setChar((c) => ({
                                        ...c,
                                        inventory: [...(c.inventory || []), { id: it.id, name: it.name, qty: it.default_qty || 1 }],
                                    }));
                                }}
                                onCreatenew={() => window.dispatchEvent(new CustomEvent('forge', { detail: 'item' }))}
                            />
                            <div className="et-studio-inv-adhoc">
                                <input
                                    type="text"
                                    className="et-studio-input"
                                    value={adHocItem}
                                    placeholder="Custom item name"
                                    onChange={(e) => setAdHocItem(e.target.value)}
                                    onKeyDown={(e) => {
                                        if (e.key !== 'Enter') return;
                                        const label = adHocItem.trim();
                                        if (!label) return;
                                        setChar((c) => ({ ...c, inventory: [...(c.inventory || []), label] }));
                                        setAdHocItem('');
                                    }}
                                />
                                <GhostButton
                                    type="button"
                                    className="et-icon-action"
                                    disabled={!adHocItem.trim()}
                                    onClick={() => {
                                        const label = adHocItem.trim();
                                        if (!label) return;
                                        setChar((c) => ({ ...c, inventory: [...(c.inventory || []), label] }));
                                        setAdHocItem('');
                                    }}
                                    title="Add custom item"
                                    aria-label="Add custom item"
                                >
                                    <Icons.Plus aria-hidden />
                                </GhostButton>
                            </div>
                            <div ref={invScrollRef} className="et-studio-nav-scroll et-studio-nav-scroll--sm">
                                <EtRowList>
                                    {(char.inventory || []).map((entry, idx) => {
                                        const label = typeof entry === 'string'
                                            ? entry
                                            : (entry?.name || entry?.id || '?');
                                        const qty = typeof entry === 'object' ? (entry?.qty ?? 1) : 1;
                                        return (
                                            <EtRowItem key={`${label}-${idx}`}>
                                                <EtRow
                                                    size="sm"
                                                    actions={(
                                                        <GhostButton
                                                            type="button"
                                                            className="et-icon-action et-icon-action--remove"
                                                            onClick={() => setChar((c) => ({
                                                                ...c,
                                                                inventory: (c.inventory || []).filter((_, i) => i !== idx),
                                                            }))}
                                                            title="Remove item"
                                                            aria-label="Remove item"
                                                        >
                                                            <Icons.Trash aria-hidden />
                                                        </GhostButton>
                                                    )}
                                                >
                                                    <div className="et-row__meta">
                                                        <span className="et-row__title">{label}</span>
                                                        {typeof entry === 'object' ? (
                                                            <label className="et-studio-inv-count">
                                                                <span className="et-studio-field__l">Count</span>
                                                                <input
                                                                    type="number"
                                                                    min={1}
                                                                    className="et-studio-input et-studio-input--qty"
                                                                    value={qty}
                                                                    onChange={(e) => {
                                                                        const q = Math.max(1, parseInt(e.target.value, 10) || 1);
                                                                        setChar((c) => {
                                                                            const inv = [...(c.inventory || [])];
                                                                            inv[idx] = { ...entry, qty: q };
                                                                            return { ...c, inventory: inv };
                                                                        });
                                                                    }}
                                                                />
                                                            </label>
                                                        ) : null}
                                                    </div>
                                                </EtRow>
                                            </EtRowItem>
                                        );
                                    })}
                                </EtRowList>
                            </div>
                        </section>
                        <section className="et-studio-section">
                            <h3 className="et-studio-h3">Goals</h3>
                            <textarea
                                className="et-studio-textarea"
                                rows={2}
                                value={(char.goals || []).join('\n')}
                                onChange={(e) => {
                                    const goals = e.target.value.split('\n').map((x) => x.trim()).filter(Boolean);
                                    setChar((c) => ({ ...c, goals }));
                                }}
                                placeholder="One goal per line"
                            />
                        </section>
                        <label className="et-studio-field">
                            <span className="et-studio-field__l">Combat behavior</span>
                            <textarea
                                className="et-studio-textarea"
                                rows={2}
                                value={char.combat_behavior || ''}
                                onChange={(e) => setChar((c) => ({ ...c, combat_behavior: e.target.value }))}
                            />
                        </label>
                    </>
                ) : null}
                <section className="et-studio-section">
                    <h3 className="et-studio-h3">Hard rules</h3>
                    {String(char.name || '').trim() ? (
                        <LibraryRulesSection
                            apiBase={apiBase}
                            title={`Rules: ${char.name}`}
                            scope="character"
                            scopeKey={char.name}
                        />
                    ) : (
                        <p className="et-studio-muted">Name required.</p>
                    )}
                </section>
            </div>
            <div className="et-studio-editor__col et-studio-editor__col--fields">
                <div className="et-studio-editor__head">
                    <h2 className="et-studio-h2">Character</h2>
                    <div className="et-studio-editor__head-actions">
                        <GhostButton
                            type="button"
                            className={STUDIO_TOOLBAR_BTN_CLASS}
                            onClick={jsonMode ? exitJsonMode : enterJsonMode}
                            title={jsonMode ? 'Switch to form view' : 'Edit as raw JSON'}
                        >
                            {jsonMode ? 'Form' : 'JSON'}
                        </GhostButton>
                        <GhostButton
                            type="button"
                            className="et-studio-btn et-studio-btn--sm"
                            disabled={exportBusy || hydrating || !char.name.trim()}
                            onClick={() => void handleExportCharacter()}
                        >
                            {exportBusy ? 'Exporting…' : 'Export'}
                        </GhostButton>
                        <GhostButton
                            type="button"
                            className="et-studio-btn et-studio-btn--sm"
                            disabled={importBusy || hydrating}
                            onClick={() => importFileRef.current?.click()}
                        >
                            {importBusy ? 'Importing…' : 'Import'}
                        </GhostButton>
                        <input
                            ref={importFileRef}
                            type="file"
                            accept=".json,application/json"
                            className="et-studio-hidden-input"
                            onChange={(e) => {
                                const f = e.target.files?.[0];
                                if (f) void handleImportCharacterFile(f);
                            }}
                        />
                        <div className="et-studio-editor__head-primary-actions">
                            {canOpenCharacterDeploy ? (
                                <button
                                    type="button"
                                    className="et-btn et-type-btn et-studio-btn et-studio-btn--primary et-studio-btn--chat"
                                    disabled={chatBusy || saveState === 'saving' || hydrating || jsonMode}
                                    onClick={() => void handleOpenCharacterDeploy()}
                                    title="Chat with this character"
                                    aria-label="Chat with this character"
                                >
                                    {chatBusy ? 'Saving…' : 'Chat'}
                                </button>
                            ) : null}
                            <PrimaryButton
                                type="button"
                                className="et-studio-btn et-studio-btn--primary"
                                disabled={jsonMode ? !jsonText.trim() : (!char.name.trim() || saveState === 'saving')}
                                onClick={jsonMode ? saveFromJson : save}
                            >
                                {saveState === 'saving' ? 'Saving…' : saveState === 'ok' ? 'Saved' : 'Save'}
                            </PrimaryButton>
                        </div>
                    </div>
                </div>
                {isPersona ? <div className="et-studio-persona-tag">Persona</div> : null}
                {(char.import_review_recommended && (char.import_source || '').trim()) ? (
                    <div className="et-studio-import-hint-banner" role="status">
                        Imported from <span className="et-studio-import-hint-strong">{char.import_source}</span>.
                        <GhostButton
                            type="button"
                            className="et-studio-import-hint-dismiss et-btn--icon"
                            onClick={() => setChar((c) => ({ ...c, import_review_recommended: false }))}
                            title="Dismiss"
                            aria-label="Dismiss import notice"
                        >
                            <Icons.X className="et-studio-chip__icon" aria-hidden />
                        </GhostButton>
                    </div>
                ) : null}
                {architectBanner ? <StudioBanner variant="ok">{architectBanner}</StudioBanner> : null}
                {architectErr ? <StudioBanner variant="err">{architectErr}</StudioBanner> : null}
                {charLintIssues.filter((i) => i.severity === 'error').length > 0 ? (
                    <StudioBanner variant="integrity">
                        {charLintIssues.filter((i) => i.severity === 'error').length}
                        {' '}
                        integrity issue(s) for this character:
                        {' '}
                        {charLintIssues.filter((i) => i.severity === 'error').map((i) => i.message).join(' ')}
                    </StudioBanner>
                ) : null}
                {saveState.startsWith('err') ? (
                    <StudioBanner variant="err">{saveState.slice(4)}</StudioBanner>
                ) : null}
                {jsonMode ? (
                    <div className="et-studio-json-editor">
                        {jsonErr ? <StudioBanner variant="err">{jsonErr}</StudioBanner> : null}
                        <textarea
                            className="et-studio-textarea et-studio-textarea--json"
                            value={jsonText}
                            onChange={(e) => { setJsonText(e.target.value); setJsonErr(''); }}
                            rows={28}
                            spellCheck={false}
                            placeholder="Paste character JSON here..."
                        />
                    </div>
                ) : (
                <>
                <StudioPanelGroup title="Identity" flush>
                        <PortraitUpload
                            apiBase={apiBase}
                            worldId={isPersona ? 'standalone' : editingContext}
                            charId={charKeyForPortrait}
                            portraitUrl={char.portrait}
                            name={char.name}
                            isCardPortrait={isCardPortrait}
                            onPortraitSaved={(url) => setChar((c) => ({ ...c, portrait: url }))}
                        />
                        {isNew && typeof onRequestImport === 'function' ? (
                            <GhostButton
                                type="button"
                                className="et-studio-btn et-studio-char-import-follow"
                                onClick={() => onRequestImport(editingContext)}
                            >
                                Import character
                            </GhostButton>
                        ) : null}

                        <label className="et-studio-field">
                            <span className="et-studio-field__l">Name</span>
                            <input
                                type="text"
                                className="et-studio-input"
                                value={char.name}
                                onChange={(e) => setChar((c) => ({ ...c, name: e.target.value }))}
                            />
                        </label>
                        <label className="et-studio-field">
                            <span className="et-studio-field__l">Type</span>
                            <CustomSelect
                                value={char.type || 'character'}
                                onChange={(v) => setChar((c) => ({ ...c, type: v }))}
                                options={[
                                    { label: 'character', value: 'character' },
                                    { label: 'persona', value: 'persona' },
                                ]}
                            />
                        </label>
                </StudioPanelGroup>

                <StudioPanelGroup title="Voice" defaultOpen={false}>
                        <label className="et-studio-field">
                            <span className="et-studio-field__l">Personality</span>
                            <textarea
                                className="et-studio-textarea"
                                rows={3}
                                value={char.personality}
                                onChange={(e) => setChar((c) => ({ ...c, personality: e.target.value }))}
                            />
                        </label>
                        <label className="et-studio-field">
                            <span className="et-studio-field__l">Speaking style</span>
                            <textarea
                                className="et-studio-textarea"
                                rows={2}
                                value={char.speech_style}
                                onChange={(e) => setChar((c) => ({ ...c, speech_style: e.target.value }))}
                            />
                        </label>
                </StudioPanelGroup>

                <StudioPanelGroup title="Background & history" defaultOpen={false}>
                        <label className="et-studio-field">
                            <span className="et-studio-field__l">Background</span>
                            <textarea
                                className="et-studio-textarea"
                                rows={3}
                                value={char.background}
                                onChange={(e) => setChar((c) => ({ ...c, background: e.target.value }))}
                            />
                        </label>
                </StudioPanelGroup>

                <StudioPanelGroup title="Dialogue" defaultOpen={false}>
                        <label className="et-studio-field">
                            <span className="et-studio-field__l">First message</span>
                            <textarea
                                className="et-studio-textarea"
                                rows={3}
                                value={char.first_message}
                                onChange={(e) => setChar((c) => ({ ...c, first_message: e.target.value }))}
                            />
                        </label>
                        <div className="et-studio-field">
                            <span className="et-studio-field__l">Starting scenarios</span>
                            {(char.starting_scenarios || []).map((row, i) => (
                                <div key={`scenario-${i}`} className="et-studio-scenario-row">
                                    <input
                                        type="text"
                                        className="et-studio-input"
                                        placeholder="Title (e.g. Coffee shop)"
                                        value={row?.title || ''}
                                        onChange={(e) => setChar((c) => {
                                            const next = [...(c.starting_scenarios || [])];
                                            next[i] = { ...next[i], title: e.target.value };
                                            return { ...c, starting_scenarios: next };
                                        })}
                                    />
                                    <textarea
                                        className="et-studio-textarea"
                                        rows={2}
                                        placeholder="Opening guidance — tone, stakes, how to approach the start"
                                        value={row?.scenario || row?.scene || ''}
                                        onChange={(e) => setChar((c) => {
                                            const next = [...(c.starting_scenarios || [])];
                                            next[i] = { ...next[i], scenario: e.target.value };
                                            return { ...c, starting_scenarios: next };
                                        })}
                                    />
                                    <GhostButton
                                        type="button"
                                        className="et-icon-action et-icon-action--remove"
                                        title="Remove scenario"
                                        aria-label={`Remove scenario ${i + 1}`}
                                        onClick={() => setChar((c) => ({
                                            ...c,
                                            starting_scenarios: (c.starting_scenarios || []).filter((_, j) => j !== i),
                                        }))}
                                    >
                                        <Icons.Trash aria-hidden />
                                    </GhostButton>
                                </div>
                            ))}
                            <GhostButton
                                type="button"
                                className="et-studio-btn et-studio-btn--sm"
                                onClick={() => setChar((c) => ({
                                    ...c,
                                    starting_scenarios: [...(c.starting_scenarios || []), ...emptyStartingScenarioRow()],
                                }))}
                            >
                                Add scenario
                            </GhostButton>
                        </div>
                        <label className="et-studio-field">
                            <span className="et-studio-field__l">Example dialogue</span>
                            <textarea
                                className="et-studio-textarea"
                                rows={6}
                                value={char.mes_example}
                                placeholder={'{{char}}: *looks up* "Short line."\n{{user}}: *steps closer* "Reply."\n{{char}}: "Another line."'}
                                onChange={(e) => setChar((c) => ({ ...c, mes_example: e.target.value }))}
                            />
                        </label>
                </StudioPanelGroup>

                {!isGlobalContext ? (
                    <StudioPanelGroup title="World fields" defaultOpen={false}>
                        <WorldFields
                            schemaDefs={schemaDefs}
                            values={char.world_fields}
                            onChange={(wf) => setChar((c) => ({ ...c, world_fields: wf }))}
                        />
                    </StudioPanelGroup>
                ) : null}

                </>
                )}

                {!isNew && charId ? (
                    <div className="et-studio-danger-zone">
                        {editingContext !== 'standalone' ? (
                            <GhostButton
                                type="button"
                                className="et-studio-btn mb-2"
                                disabled={promoteBusy}
                                onClick={() => void handlePromoteToLibrary()}
                            >
                                {promoteBusy ? 'Promoting…' : 'Promote to library'}
                            </GhostButton>
                        ) : null}
                        <GhostButton
                            type="button"
                            className="et-studio-btn et-studio-btn--danger et-btn--danger"
                            onClick={() => void handleDeleteCharacter()}
                        >
                            {editingContext === 'standalone' ? 'Delete character' : 'Remove from world'}
                        </GhostButton>
                    </div>
                ) : null}
            </div>
        </div>
    );
}
