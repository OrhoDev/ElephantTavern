import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import NarrativeSeed from './components/NarrativeSeed';
import PortraitUpload from './components/PortraitUpload';
import WorldFields from './components/WorldFields';
import RelationshipList from './components/RelationshipList';
import AgendaList from './components/AgendaList';
import EntityCombobox from '../components/ui/EntityCombobox';
import CustomSelect from '../components/ui/CustomSelect';
import GhostButton from '../components/ui/GhostButton';
import PrimaryButton from '../components/ui/PrimaryButton';
import { Icons } from '../components/ui/Icons';
import { EtRow, EtRowItem, EtRowList } from '../components/ui/EtRow';
import LibraryRulesSection from '../components/library/LibraryRulesSection';
import StudioBanner from './components/StudioBanner';
import StudioIntegrityBanner from './components/StudioIntegrityBanner';
import { fixLintIssue as runLintFix } from './lintFixes';
import { StudioSectionTitle } from './components/StudioHint';
import {
    buildCharacterExportDocument,
    buildCharacterSaveBody,
    buildPersonaInstanceSaveBody,
    mergeParsedIntoCharForm,
    agendasFromJson,
    deriveGoalsFromAgendas,
    unwrapImportedCharacterJson,
} from './utils/characterPayload';
import StudioPanelGroup from './components/StudioPanelGroup';
import SecretsEditor from './components/SecretsEditor';
import EditingContextSelect from './components/EditingContextSelect';
import { STUDIO_TOOLBAR_BTN_CLASS } from './utils/studioToolbarButton';
import { useNarrowLayout } from '../hooks/useNarrowLayout';
import { useNotifications } from '../context/NotificationContext';
import StudioMobileSectionNav from './StudioMobileSectionNav';

const CHAR_MOBILE_SECTIONS = [
    { id: 'identity', label: 'Identity' },
    { id: 'story', label: 'Story' },
    { id: 'vitals', label: 'Vitals' },
    { id: 'combat', label: 'Combat' },
    { id: 'generate', label: 'Generate' },
];

function slugify(name) {
    return (name || '')
        .trim()
        .toLowerCase()
        .replace(/[^a-z0-9]+/g, '_')
        .replace(/^_|_$/g, '') || 'character';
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
        agendas: [],
        goals: [],
        enemies: [],
        inventory: [],
        secrets: [],
        import_source: '',
        import_review_recommended: false,
        import_warnings: [],
        import_empty_fields: [],
        default_persona: false,
        home_location: '',
        work_location: '',
        location: '',
        encounter_chance: '',
        encounter_priority: '',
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
    const statusScrollRef = useRef(null);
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
    const [charLintIssues, setCharLintIssues] = useState([]);
    const [baselineSnap, setBaselineSnap] = useState(null);
    const [hydrating, setHydrating] = useState(false);
    const narrow = useNarrowLayout();
    const [mobileSection, setMobileSection] = useState(null);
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
    const [liveConfig, setLiveConfig] = useState({ character_schema: [] });

    useEffect(() => {
        let cancelled = false;
        (async () => {
            try {
                const r = await fetch(`${base}/api/world_config?world=${encodeURIComponent(editingContext)}`);
                const cfg = r.ok ? await r.json() : {};
                if (!cancelled) {
                    setLiveConfig({
                        character_schema: Array.isArray(cfg.character_schema) ? cfg.character_schema : [],
                    });
                }
            } catch {
                if (!cancelled) setLiveConfig({ character_schema: [] });
            }
        })();
        return () => {
            cancelled = true;
        };
    }, [base, editingContext]);

    const schemaDefs = useMemo(() => {
        const rows = liveConfig.character_schema || [];
        return rows.length ? rows : [];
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
                    ? c.relationship_triples.map((t) => ({
                        predicate: t.predicate || '',
                        object: t.object || '',
                        context: t.context || t.memo || '',
                    }))
                    : triplesFromRels,
            import_source: c.import_source || c.imported_from || c.meta_import_source || '',
            import_notes: c.import_notes || c.meta_import_notes || '',
            import_review_recommended:
                c.import_review_recommended === true
                || (Array.isArray(c.import_warnings) && c.import_warnings.length > 0),
            import_warnings: Array.isArray(c.import_warnings) ? c.import_warnings : [],
            import_empty_fields: Array.isArray(c.import_empty_fields) ? c.import_empty_fields : [],
            _base: c,
                _libraryBase: libraryBase || (ec === 'standalone' ? c : null),
            });
        setChar(next);
            setEditingContext(ec);
        setRelSuggestions([]);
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

    const isBlankField = (v) => {
        if (v == null) return true;
        if (Array.isArray(v)) return v.length === 0;
        const s = String(v).trim();
        return !s || s === 'Not specified.';
    };

    const mergeArchitect = (data, { emptyOnly = false } = {}) => {
        setChar((prev) => {
            const next = { ...prev };
            const keepBase = prev._base;
            const assign = (targetKey, srcKey = targetKey) => {
                const v = data?.[srcKey];
                if (v == null) return;
                if (emptyOnly && !isBlankField(next[targetKey])) return;
                next[targetKey] = typeof v === 'string' ? v : String(v);
            };
            if (!emptyOnly || isBlankField(next.name)) assign('name');
            assign('appearance');
            assign('personality');
            assign('speech_style', 'speaking_style');
            assign('background');
            if (data?.first_message != null && (!emptyOnly || isBlankField(next.first_message))) {
                next.first_message =
                    typeof data.first_message === 'string' ? data.first_message : String(data.first_message);
            }
            assign('mes_example', 'example_dialogue');
            if ((!emptyOnly || isBlankField(next.agendas)) && Array.isArray(data?.agendas) && data.agendas.length) {
                next.agendas = agendasFromJson(data);
                next.goals = deriveGoalsFromAgendas(next.agendas);
            } else if ((!emptyOnly || isBlankField(next.agendas)) && Array.isArray(data?.goals) && data.goals.length) {
                next.agendas = agendasFromJson({ goals: data.goals });
                next.goals = deriveGoalsFromAgendas(next.agendas);
            }

            const wf = data.world_fields;
            if (wf && typeof wf === 'object' && !Array.isArray(wf)) {
                if (!emptyOnly || !next.world_fields || !Object.keys(next.world_fields).length) {
                next.world_fields = { ...wf };
                }
            }
            next._base = keepBase;
            return next;
        });
        if (!emptyOnly) {
        const rel = data.suggested_relationships;
        setRelSuggestions(
            Array.isArray(rel)
                ? rel.map((r) => ({ predicate: r.predicate || '', object: r.object || '' }))
                : [],
        );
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

    const [charLintBusy, setCharLintBusy] = useState(false);

    const fixCharLintIssue = useCallback(async (issue) => {
        const worldId = editingContext && editingContext !== 'standalone' ? editingContext : '';
        if (!worldId) return;
        setCharLintBusy(true);
        try {
            await runLintFix(
                { apiBase: base, worldId, issue, notify },
                async () => {
                    await runCharLint();
                },
            );
        } finally {
            setCharLintBusy(false);
        }
    }, [base, editingContext, notify, runCharLint]);

    const runArchitect = async (seedOverride) => {
        setArchitectErr('');
        setArchitectBanner('');
        setArchitectBusy(true);
        try {
            const schema_fields = schemaDefs.map((s) => s.name).filter(Boolean);
            const res = await fetch(`${base}/api/studio/analyst/character`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({
                    seed: typeof seedOverride === 'string' ? seedOverride : seed,
                    world_id: editingContext === 'standalone' ? null : editingContext,
                    schema_fields,
                }),
            });
            if (!res.ok) {
                const t = await res.text();
                setArchitectErr(t || 'Generation failed');
                return;
            }
            const data = await res.json();
            if (data?.seed_error) {
                setArchitectErr(String(data.seed_error));
                return;
            }
            mergeArchitect(data);
            setArchitectBanner('Generation complete. Review the fields on the right, then save.');
            setTimeout(() => setArchitectBanner(''), 5000);
        } catch (e) {
            const raw = String(e?.message || e || '');
            const timedOut = /failed to fetch|networkerror|aborted|timeout/i.test(raw);
            setArchitectErr(
                timedOut
                    ? 'Architect timed out while reading the seed. Keep this tab open and try again.'
                    : raw,
            );
        } finally {
            setArchitectBusy(false);
        }
    };

    const cardSeedFromChar = () => {
        const parts = [
            char.name && `Name: ${char.name}`,
            char.appearance && `Appearance: ${char.appearance}`,
            char.personality && `Personality: ${char.personality}`,
            char.background && `Background: ${char.background}`,
            char.first_message && `Greeting: ${char.first_message}`,
            char.mes_example && `Examples: ${char.mes_example}`,
            char.import_notes && `Creator notes: ${char.import_notes}`,
        ].filter(Boolean);
        return parts.join('\n\n');
    };

    const fillMissingWithAI = async () => {
        const seedText = String(seed || '').trim() || cardSeedFromChar();
        if (!seedText) {
            setArchitectErr('Need some card text to fill from.');
            return;
        }
        setArchitectErr('');
        setArchitectBanner('');
        setArchitectBusy(true);
        try {
            const schema_fields = schemaDefs.map((s) => s.name).filter(Boolean);
            const res = await fetch(`${base}/api/studio/analyst/character`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({
                    seed: seedText,
                    world_id: editingContext === 'standalone' ? null : editingContext,
                    schema_fields,
                }),
            });
            if (!res.ok) {
                const t = await res.text();
                setArchitectErr(t || 'Generation failed');
                return;
            }
            const data = await res.json();
            if (data?.seed_error) {
                setArchitectErr(String(data.seed_error));
                return;
            }
            mergeArchitect(data, { emptyOnly: true });
            setArchitectBanner('Filled empty fields only. Review, then Save. Card-authored text was left untouched.');
            setTimeout(() => setArchitectBanner(''), 7000);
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

    const mobileChunkHidden = (id) => narrow && mobileSection !== id;
    const mobilePanelHidden = (id) => narrow && mobileSection !== id;

    return (
        <div className={`et-studio-editor et-studio-editor--char${narrow ? ' et-studio-editor--mobile-pager' : ''}`}>
            <div
                className="et-studio-editor__col et-studio-editor__col--seed"
                hidden={narrow && mobileSection !== 'generate' && mobileSection !== 'story' && mobileSection !== 'vitals' && mobileSection !== 'combat'}
            >
                {!isNew && charId ? (
                    <div className="et-studio-context-head">
                        <EditingContextSelect
                            value={editingContext}
                            onChange={handleEditingContextChange}
                            linkedWorlds={linkedWorlds}
                            allWorlds={allWorlds}
                            locked={lockEditingContext}
                        />
                    </div>
                ) : null}
                <div hidden={mobileChunkHidden('generate')}>
                <NarrativeSeed
                    generateWhat="character"
                    defaultOpen
                    value={seed}
                    onChange={setSeed}
                    onRunArchitect={runArchitect}
                    architectBusy={architectBusy}
                    apiBase={apiBase}
                    placeholder="Paste notes, a wiki page, or an https link…"
                >
                    {architectBanner ? <StudioBanner variant="ok">{architectBanner}</StudioBanner> : null}
                    {architectErr ? <StudioBanner variant="err">{architectErr}</StudioBanner> : null}
                </NarrativeSeed>
                </div>
                <div hidden={mobileChunkHidden('story')}>
                <RelationshipList
                    subjectName={char.name}
                    triples={char.relationship_triples}
                    onChange={(triples) => setChar((c) => ({ ...c, relationship_triples: triples }))}
                    suggestionChips={relSuggestions}
                    onAddSuggestion={(s) => {
                        setChar((c) => ({
                            ...c,
                            relationship_triples: [
                                ...c.relationship_triples,
                                { predicate: s.predicate, object: s.object, context: '' },
                            ],
                        }));
                        setRelSuggestions((prev) => prev.filter((x) => x !== s));
                    }}
                    onDismissSuggestion={(i) => setRelSuggestions((prev) => prev.filter((_, j) => j !== i))}
                    otherNames={otherNames}
                />
                {!isPersona ? (
                    <AgendaList
                        agendas={char.agendas || []}
                        onChange={(agendas) => {
                            setChar((c) => ({
                                ...c,
                                agendas,
                                goals: deriveGoalsFromAgendas(agendas),
                            }));
                        }}
                    />
                ) : null}
                </div>
                {!isGlobalContext ? (
                    <div hidden={mobileChunkHidden('vitals')}>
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
                    </div>
                ) : null}
                {!isGlobalContext ? (
                    <div hidden={mobileChunkHidden('combat')}>
                        <section className="et-studio-section">
                            <h3 className="et-studio-h3">Techniques</h3>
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
                            <StudioSectionTitle hint="Starting gear for new sessions.">
                                Inventory
                            </StudioSectionTitle>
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
                            <StudioSectionTitle hint="Applied when a new session starts. Turns is how long it lasts (−1 until cleared).">
                                Starting status
                            </StudioSectionTitle>
                            <EntityCombobox
                                apiBase={apiBase}
                                endpoint="/api/library/status"
                                placeholder="Search statuses…"
                                upwards
                                onSelect={(st) => {
                                    const id = String(st.id || st.name || '').trim();
                                    if (!id) return;
                                    const current = char.state?.status_effects || {};
                                    if (Object.keys(current).some((k) => k.toLowerCase() === id.toLowerCase()
                                        || k.toLowerCase() === String(st.name || '').trim().toLowerCase())) {
                                        return;
                                    }
                                    const def = Number(st.mechanics?.duration_default);
                                    const turns = Number.isFinite(def) ? def : 3;
                                    setChar((c) => ({
                                        ...c,
                                        state: {
                                            ...(c.state || {}),
                                            status_effects: {
                                                ...(c.state?.status_effects || {}),
                                                [id]: turns,
                                            },
                                        },
                                    }));
                                }}
                                onCreatenew={() => window.dispatchEvent(new CustomEvent('forge', { detail: 'status' }))}
                            />
                            <div ref={statusScrollRef} className="et-studio-nav-scroll et-studio-nav-scroll--sm">
                                <EtRowList>
                                    {Object.entries(char.state?.status_effects || {}).map(([sid, turns]) => (
                                        <EtRowItem key={sid}>
                                            <EtRow
                                                size="sm"
                                                actions={(
                                                    <GhostButton
                                                        type="button"
                                                        className="et-icon-action et-icon-action--remove"
                                                        onClick={() => setChar((c) => {
                                                            const next = { ...(c.state?.status_effects || {}) };
                                                            delete next[sid];
                                                            return {
                                                                ...c,
                                                                state: { ...(c.state || {}), status_effects: next },
                                                            };
                                                        })}
                                                        title="Remove status"
                                                        aria-label="Remove status"
                                                    >
                                                        <Icons.Trash aria-hidden />
                                                    </GhostButton>
                                                )}
                                            >
                                                <div className="et-row__meta">
                                                    <span className="et-row__title">{sid}</span>
                                                    <label className="et-studio-inv-count">
                                                        <span className="et-studio-field__l">Turns</span>
                                                        <input
                                                            type="number"
                                                            min={-1}
                                                            className="et-studio-input et-studio-input--qty"
                                                            value={turns ?? 3}
                                                            onChange={(e) => {
                                                                const n = parseInt(e.target.value, 10);
                                                                const v = Number.isFinite(n) ? n : 3;
                                                                setChar((c) => ({
                                                                    ...c,
                                                                    state: {
                                                                        ...(c.state || {}),
                                                                        status_effects: {
                                                                            ...(c.state?.status_effects || {}),
                                                                            [sid]: v,
                                                                        },
                                                                    },
                                                                }));
                                                            }}
                                                        />
                                                    </label>
                                                </div>
                                            </EtRow>
                                        </EtRowItem>
                                    ))}
                                </EtRowList>
                            </div>
                        </section>
                        <label className="et-studio-field">
                            <span className="et-studio-field__head">
                                <span className="et-studio-field__l">Combat behavior</span>
                                <span className="et-studio-field__meta">
                                    Recommended: {(char.combat_behavior || '').length}/240 chars
                                </span>
                            </span>
                            <textarea
                                className="et-studio-textarea"
                                rows={2}
                                value={char.combat_behavior || ''}
                                onChange={(e) => setChar((c) => ({ ...c, combat_behavior: e.target.value }))}
                            />
                        </label>
                    </div>
                ) : null}
            </div>
            <div className="et-studio-editor__col et-studio-editor__col--fields">
                {narrow && mobileSection === null ? (
                    <StudioMobileSectionNav
                        sections={CHAR_MOBILE_SECTIONS}
                        onSelect={setMobileSection}
                    />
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
                <div className="et-studio-editor__head" data-et-tour="studio-char-toolbar">
                    <h2 className="et-studio-h2">Character</h2>
                    <div className="et-studio-editor__head-actions">
                        {/* JSON mode and .json file transfer are desktop work (see
                            components/JsonPasteImport.jsx). */}
                        {!narrow ? (
                            <>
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
                            </>
                        ) : null}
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
                                    title="Talk with this character"
                                    aria-label="Talk with this character"
                                >
                                    {chatBusy ? 'Saving…' : 'Talk'}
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
                {(char.import_review_recommended || (char.import_warnings || []).length) ? (
                    <div className="et-studio-import-hint-banner" role="status">
                        Imported from <span className="et-studio-import-hint-strong">{char.import_source || 'character card'}</span>.
                        Review mapped fields before play.
                        {(char.import_empty_fields || []).length ? (
                            <span> Empty: {(char.import_empty_fields || []).join(', ')}.</span>
                        ) : null}
                        <GhostButton
                            type="button"
                            className="et-studio-btn"
                            disabled={architectBusy}
                            onClick={() => void fillMissingWithAI()}
                        >
                            {architectBusy ? 'Filling…' : 'Fill missing fields with AI'}
                        </GhostButton>
                        <GhostButton
                            type="button"
                            className="et-studio-import-hint-dismiss et-btn--icon"
                            onClick={() => setChar((c) => ({ ...c, import_review_recommended: false, import_warnings: [] }))}
                            title="Dismiss"
                            aria-label="Dismiss import notice"
                        >
                            <Icons.X className="et-studio-chip__icon" aria-hidden />
                        </GhostButton>
                    </div>
                ) : null}
                <StudioIntegrityBanner
                    issues={charLintIssues}
                    onFix={fixCharLintIssue}
                    busy={charLintBusy}
                    titleSuffix="for this character"
                />
                {saveState.startsWith('err') ? (
                    <StudioBanner variant="err">{saveState.slice(4)}</StudioBanner>
                ) : null}
                {jsonMode && !narrow ? (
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
                <div data-et-tour="studio-char-panels" hidden={narrow && mobileSection === null}>
                <div hidden={mobilePanelHidden('identity')}>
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
                <div className="et-studio-field">
                    <span className="et-studio-field__l">Type</span>
                    <CustomSelect
                        value={char.type || 'character'}
                        onChange={(v) => setChar((c) => ({ ...c, type: v }))}
                        options={[
                            { label: 'character', value: 'character' },
                            { label: 'persona', value: 'persona' },
                        ]}
                    />
                </div>
                        {isPersona && editingContext === 'standalone' ? (
                            <label
                                className="et-studio-check-inline"
                                title="Used when starting a world without picking a persona. Only one default at a time."
                            >
                                <input
                                    type="checkbox"
                                    checked={char.default_persona === true}
                                    onChange={(e) => setChar((c) => ({
                                        ...c,
                                        default_persona: e.target.checked,
                                    }))}
                                />
                                <span>Default persona</span>
                </label>
                        ) : null}
                </StudioPanelGroup>
                </div>

                <div hidden={mobilePanelHidden('story')}>
                <StudioPanelGroup title="Appearance" defaultOpen={false}>
                        <label className="et-studio-field">
                            <span className="et-studio-field__head">
                                <span className="et-studio-field__l">Appearance</span>
                                <span className="et-studio-field__meta">
                                    Recommended: {(char.appearance || '').length}/280 chars
                                </span>
                            </span>
                            <textarea
                                className="et-studio-textarea"
                                rows={4}
                                value={char.appearance}
                                onChange={(e) => setChar((c) => ({ ...c, appearance: e.target.value }))}
                                aria-label="Appearance"
                            />
                        </label>
                </StudioPanelGroup>

                <StudioPanelGroup title="Voice & dialogue" defaultOpen={false}>
                <label className="et-studio-field">
                    <span className="et-studio-field__head">
                        <span className="et-studio-field__l">Personality</span>
                        <span className="et-studio-field__meta">
                            Recommended: {(char.personality || '').length}/400 chars
                        </span>
                    </span>
                    <textarea
                        className="et-studio-textarea"
                        rows={3}
                        value={char.personality}
                        onChange={(e) => setChar((c) => ({ ...c, personality: e.target.value }))}
                    />
                </label>
                <label className="et-studio-field">
                    <span className="et-studio-field__head">
                        <span className="et-studio-field__l">Speaking style</span>
                        <span className="et-studio-field__meta">
                            Recommended: {(char.speech_style || '').length}/200 chars
                        </span>
                    </span>
                    <textarea
                        className="et-studio-textarea"
                        rows={2}
                        value={char.speech_style}
                        onChange={(e) => setChar((c) => ({ ...c, speech_style: e.target.value }))}
                    />
                </label>
                <label className="et-studio-field">
                    <span className="et-studio-field__l">First message</span>
                    <textarea
                        className="et-studio-textarea"
                        rows={3}
                        value={char.first_message}
                        onChange={(e) => setChar((c) => ({ ...c, first_message: e.target.value }))}
                    />
                </label>
                <label className="et-studio-field">
                    <span className="et-studio-field__head">
                        <span className="et-studio-field__l">Example dialogue</span>
                        <span className="et-studio-field__meta">
                            Recommended: {(char.mes_example || '').length}/400 chars
                        </span>
                    </span>
                    <textarea
                        className="et-studio-textarea"
                        rows={6}
                        value={char.mes_example}
                        placeholder={'{{char}}: "Line."\n{{user}}: "Reply."'}
                        onChange={(e) => setChar((c) => ({ ...c, mes_example: e.target.value }))}
                    />
                </label>
                </StudioPanelGroup>

                <StudioPanelGroup title="Background" defaultOpen={false}>
                <label className="et-studio-field">
                    <span className="et-studio-field__head">
                        <span className="et-studio-field__l">Background</span>
                        <span className="et-studio-field__meta">
                            Recommended: {(char.background || '').length}/400 chars
                        </span>
                    </span>
                    <textarea
                        className="et-studio-textarea"
                        rows={3}
                        value={char.background}
                        onChange={(e) => setChar((c) => ({ ...c, background: e.target.value }))}
                        aria-label="Background"
                    />
                </label>
                </StudioPanelGroup>

                <SecretsEditor
                    secrets={char.secrets || []}
                    onChange={(rows) => setChar((c) => ({ ...c, secrets: rows }))}
                />
                </div>

                <div hidden={mobilePanelHidden('identity')}>
                <StudioPanelGroup
                    title="Hard rules"
                    hint="The model must not break these."
                    defaultOpen={false}
                >
                    {String(char.name || '').trim() ? (
                        <LibraryRulesSection
                            apiBase={apiBase}
                            title=""
                            scope="character"
                            scopeKey={char.name}
                            worldId={editingContext}
                        />
                    ) : (
                        <p className="et-studio-muted">Name required.</p>
                    )}
                </StudioPanelGroup>

                {!isGlobalContext ? (
                    <StudioPanelGroup
                        title="Presence and encounters"
                        hint="Where this NPC belongs for occupancy inject (world play). Leave blank if they only appear via story."
                        defaultOpen={false}
                    >
                        <label className="et-studio-field">
                            <span className="et-studio-field__l">home_location</span>
                            <input
                                type="text"
                                className="et-studio-input"
                                placeholder="Where they live (structured location name)"
                                value={char.home_location || ''}
                                onChange={(e) => setChar((c) => ({ ...c, home_location: e.target.value }))}
                            />
                        </label>
                        <label className="et-studio-field">
                            <span className="et-studio-field__l">work_location</span>
                            <input
                                type="text"
                                className="et-studio-input"
                                placeholder="Where they work (structured location name)"
                                value={char.work_location || ''}
                                onChange={(e) => setChar((c) => ({ ...c, work_location: e.target.value }))}
                            />
                        </label>
                        <label className="et-studio-field">
                            <span className="et-studio-field__l">location (optional primary anchor)</span>
                            <input
                                type="text"
                                className="et-studio-input"
                                value={char.location || ''}
                                onChange={(e) => setChar((c) => ({ ...c, location: e.target.value }))}
                            />
                        </label>
                        <label className="et-studio-field">
                            <span className="et-studio-field__l">encounter_chance (0–1, default 1)</span>
                            <input
                                type="number"
                                min={0}
                                max={1}
                                step={0.05}
                                className="et-studio-input"
                                value={char.encounter_chance === '' || char.encounter_chance == null ? '' : char.encounter_chance}
                                onChange={(e) =>
                                    setChar((c) => ({
                                        ...c,
                                        encounter_chance: e.target.value === '' ? '' : Number(e.target.value),
                                    }))
                                }
                            />
                        </label>
                        <label className="et-studio-field">
                            <span className="et-studio-field__l">encounter_priority</span>
                            <input
                                type="number"
                                className="et-studio-input"
                                value={char.encounter_priority === '' || char.encounter_priority == null ? '' : char.encounter_priority}
                                onChange={(e) =>
                                    setChar((c) => ({
                                        ...c,
                                        encounter_priority: e.target.value === '' ? '' : Number(e.target.value),
                                    }))
                                }
                            />
                        </label>
                    </StudioPanelGroup>
                ) : null}

                {!isGlobalContext ? (
                    <StudioPanelGroup
                        title="World fields"
                        hint="World-specific character fields."
                        defaultOpen={false}
                    >
                        <WorldFields
                            schemaDefs={schemaDefs}
                            values={char.world_fields}
                            onChange={(wf) => setChar((c) => ({ ...c, world_fields: wf }))}
                        />
                    </StudioPanelGroup>
                ) : null}
                </div>

                                        </div>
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
