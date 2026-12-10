import {
    normalizeStartingScenarios,
    sanitizeStartingScenariosForSave,
} from './startingScenarios';
import {
    agendasFromJson,
    deriveGoalsFromAgendas,
    serializeAgendas,
} from './agendaPayload';

export {
    agendasFromJson,
    deriveGoalsFromAgendas,
    serializeAgendas,
} from './agendaPayload';

export function relationshipStrength(value) {
    const n = Number(value);
    if (!Number.isFinite(n)) return null;
    return Math.min(1, Math.max(0, n));
}

/** Relationship map ↔ editor triples. */
export function relationshipTriplesFromJson(parsed) {
    const mapTriple = (t) => {
        const row = {
            predicate: String(t?.predicate || ''),
            object: String(t?.object || ''),
            context: String(t?.context || t?.memo || '').trim(),
        };
        const strength = relationshipStrength(t?.strength);
        if (strength != null) row.strength = strength;
        return row;
    };
    if (Array.isArray(parsed?.relationship_triples) && parsed.relationship_triples.length) {
        return parsed.relationship_triples.map(mapTriple);
    }
    const rels = parsed?.state?.relationships;
    if (rels && typeof rels === 'object' && !Array.isArray(rels)) {
        return Object.entries(rels).map(([object, predicate]) => ({
            predicate: String(predicate || ''),
            object: String(object || ''),
            context: '',
        }));
    }
    return [];
}

export function serializeRelationshipTriples(triples) {
    return (triples || [])
        .filter((t) => t?.predicate && t?.object)
        .map((t) => {
            const row = {
                object: String(t.object).trim(),
                predicate: String(t.predicate).trim(),
            };
            const context = String(t.context || '').trim();
            if (context) row.context = context;
            const strength = relationshipStrength(t.strength);
            if (strength != null) row.strength = strength;
            return row;
        });
}

/** Apply a DATA_GUIDE-shaped character object onto editor form state. */
export function mergeParsedIntoCharForm(parsed, prev = {}) {
    const p = parsed && typeof parsed === 'object' ? parsed : {};
    const list = (key) => (Array.isArray(p[key]) ? [...p[key]] : (prev[key] || []));
    return {
        ...prev,
        type: p.type || prev.type || 'character',
        name: p.name != null ? String(p.name) : (prev.name || ''),
        personality: p.personality != null ? String(p.personality) : (prev.personality || ''),
        speech_style: p.speech_style != null ? String(p.speech_style) : (prev.speech_style || ''),
        appearance: p.appearance != null ? String(p.appearance) : (prev.appearance || ''),
        background: p.background != null
            ? String(p.background)
            : (p.appearance != null ? String(p.appearance) : (prev.background || '')),
        combat_behavior: p.combat_behavior != null
            ? String(p.combat_behavior)
            : (prev.combat_behavior || ''),
        first_message: p.first_message != null ? String(p.first_message) : (prev.first_message || ''),
        scenario: '',
        starting_scenarios: (() => {
            if (Array.isArray(p.starting_scenarios) || p.scenario != null) {
                return sanitizeStartingScenariosForSave(normalizeStartingScenarios(p));
            }
            return prev.starting_scenarios || [];
        })(),
        mes_example: p.mes_example != null
            ? String(p.mes_example)
            : (p.example_dialogue != null ? String(p.example_dialogue) : (prev.mes_example || '')),
        portrait: p.portrait != null ? p.portrait : prev.portrait,
        default_persona: p.default_persona === true,
        world_fields: p.world_fields && typeof p.world_fields === 'object'
            ? p.world_fields
            : (prev.world_fields || {}),
        base_techniques: list('base_techniques'),
        agendas: agendasFromJson(p).length
            ? agendasFromJson(p)
            : (Array.isArray(prev.agendas) && prev.agendas.length ? prev.agendas : agendasFromJson({ goals: prev.goals })),
        goals: deriveGoalsFromAgendas(
            agendasFromJson(p).length
                ? agendasFromJson(p)
                : (Array.isArray(prev.agendas) && prev.agendas.length ? prev.agendas : agendasFromJson({ goals: prev.goals })),
        ),
        enemies: list('enemies'),
        inventory: list('inventory'),
        secrets: Array.isArray(p.secrets) ? p.secrets.map((row, i) => ({
            _clientId: row?._clientId || row?.id || `secret-${i}`,
            id: String(row?.id || ''),
            body: String(row?.body || row?.text || row?.content || ''),
            audiences: Array.isArray(row?.audiences)
                ? row.audiences.filter(Boolean).join(', ')
                : String(row?.audiences || row?.audience || ''),
            revealFlags: Array.isArray(row?.reveal?.flags)
                ? row.reveal.flags.filter(Boolean).join(', ')
                : String(row?.reveal?.flags || ''),
        })) : (prev.secrets || []),
        relationship_triples: relationshipTriplesFromJson(p).length
            ? relationshipTriplesFromJson(p)
            : (prev.relationship_triples || []),
        home_location: p.home_location != null ? String(p.home_location) : (prev.home_location || ''),
        work_location: p.work_location != null ? String(p.work_location) : (prev.work_location || ''),
        location: p.location != null ? String(p.location) : (prev.location || ''),
        encounter_chance:
            p.encounter_chance != null && p.encounter_chance !== ''
                ? Number(p.encounter_chance)
                : prev.encounter_chance,
        encounter_priority:
            p.encounter_priority != null && p.encounter_priority !== ''
                ? Number(p.encounter_priority)
                : prev.encounter_priority,
        state: p.state && typeof p.state === 'object' ? { ...p.state } : prev.state,
        _base: prev._base,
    };
}

/** Serialize editor state → engine character JSON (DATA_GUIDE fields). */
export function buildCharacterSaveBody(char, { isPersona = false } = {}) {
    const c = char && typeof char === 'object' ? char : {};
    const base = c._base && typeof c._base === 'object' ? { ...c._base } : {};
    const relMap = Object.fromEntries(
        (c.relationship_triples || [])
            .filter((t) => t?.predicate && t?.object)
            .map((t) => [t.object, t.predicate]),
    );
    const baseState = base.state && typeof base.state === 'object' ? { ...base.state } : {};
    const charState = c.state && typeof c.state === 'object' ? { ...c.state } : {};
    const appearance = String(c.appearance || '').trim();
    const personality = [String(c.personality || '').trim(), String(c.psychology_and_rp || '').trim()]
        .filter((part, index, parts) => part && parts.findIndex((item) => item.toLowerCase() === part.toLowerCase()) === index)
        .join(' ');
    const serializedAgendas = serializeAgendas(c.agendas);
    const derivedGoals = deriveGoalsFromAgendas(c.agendas);

    const body = {
        ...base,
        type: isPersona ? 'persona' : (c.type || base.type || 'character'),
        name: String(c.name || '').trim(),
        appearance: appearance || undefined,
        personality: personality || undefined,
        speech_style: String(c.speech_style || '').trim() || undefined,
        combat_behavior: String(c.combat_behavior || base.combat_behavior || '').trim() || undefined,
        portrait: c.portrait || base.portrait,
        base_techniques: Array.isArray(c.base_techniques) ? c.base_techniques : [],
        agendas: serializedAgendas.length ? serializedAgendas : undefined,
        goals: derivedGoals,
        enemies: Array.isArray(c.enemies) ? c.enemies : [],
        inventory: Array.isArray(c.inventory) ? c.inventory : [],
        secrets: (() => {
            const rows = Array.isArray(c.secrets) ? c.secrets : [];
            return rows
                .map((row) => {
                    const id = String(row?.id || '').trim();
                    const body = String(row?.body || '').trim();
                    if (!id || !body) return null;
                    const audiences = Array.isArray(row?.audiences)
                        ? row.audiences.map((part) => String(part || '').trim()).filter(Boolean)
                        : String(row?.audiences || '')
                            .split(/[,;]/)
                            .map((part) => part.trim())
                            .filter(Boolean);
                    const flags = String(row?.revealFlags || '')
                        .split(/[,;]/)
                        .map((part) => part.trim())
                        .filter(Boolean);
                    const secret = { id, body, audiences };
                    if (flags.length) secret.reveal = { flags };
                    return secret;
                })
                .filter(Boolean);
        })(),
        first_message: String(c.first_message || '').trim() || undefined,
        scenario: undefined,
        starting_scenarios: (() => {
            const rows = sanitizeStartingScenariosForSave(
                normalizeStartingScenarios({
                    starting_scenarios: c.starting_scenarios,
                    scenario: c.scenario,
                }),
            );
            return rows.length ? rows : undefined;
        })(),
        mes_example: c.mes_example || undefined,
        example_dialogue: c.mes_example || undefined,
        background: String(c.background || '').trim() || undefined,
        world_fields:
            c.world_fields && Object.keys(c.world_fields).length
                ? c.world_fields
                : base.world_fields,
        relationship_triples: serializeRelationshipTriples(c.relationship_triples),
        home_location: String(c.home_location || '').trim() || undefined,
        work_location: String(c.work_location || '').trim() || undefined,
        location: String(c.location || '').trim() || undefined,
        encounter_chance:
            c.encounter_chance != null && c.encounter_chance !== '' && !Number.isNaN(Number(c.encounter_chance))
                ? Math.min(1, Math.max(0, Number(c.encounter_chance)))
                : undefined,
        encounter_priority:
            c.encounter_priority != null && c.encounter_priority !== '' && !Number.isNaN(Number(c.encounter_priority))
                ? Number(c.encounter_priority)
                : undefined,
        state: {
            ...baseState,
            ...charState,
            form: charState.form || baseState.form || 'base',
            relationships: Object.keys(relMap).length
                ? relMap
                : (charState.relationships || baseState.relationships || {}),
        },
        import_source: String(c.import_source || base.import_source || '').trim() || undefined,
        import_notes: String(c.import_notes || base.import_notes || '').trim() || undefined,
        import_warnings: Array.isArray(c.import_warnings)
            ? c.import_warnings
            : (Array.isArray(base.import_warnings) ? base.import_warnings : []),
        import_empty_fields: Array.isArray(c.import_empty_fields)
            ? c.import_empty_fields
            : (Array.isArray(base.import_empty_fields) ? base.import_empty_fields : []),
        import_review_recommended: c.import_review_recommended === true,
    };

    if (!body.base_techniques) body.base_techniques = [];
    delete body._base;

    if (isPersona) {
        delete body.world_fields;
        delete body.base_techniques;
        delete body.unlocked_techniques;
        delete body.agendas;
        delete body.goals;
        delete body.enemies;
        delete body.inventory;
        delete body.combat_behavior;
        if (c.default_persona === true) {
            body.default_persona = true;
        }
    }

    return body;
}

/** Merged save body for world-bound persona instances (mind from form + mechanics). */
export function buildPersonaInstanceSaveBody(char, libraryBase = {}) {
    const base = libraryBase && typeof libraryBase === 'object' ? { ...libraryBase } : {};
    const mind = buildCharacterSaveBody(char, { isPersona: true });
    const mechanics = buildCharacterSaveBody(char, { isPersona: false });
    return {
        ...base,
        ...mind,
        type: 'persona',
        base_techniques: mechanics.base_techniques || [],
        agendas: mechanics.agendas || [],
        goals: mechanics.goals || [],
        enemies: mechanics.enemies || [],
        inventory: mechanics.inventory || [],
        secrets: mind.secrets || mechanics.secrets || [],
        combat_behavior: mechanics.combat_behavior,
        world_fields: mechanics.world_fields || {},
        state: mechanics.state || {},
    };
}

/** Unwrap export / bulk-import / raw card shapes into a character object. */
export function unwrapImportedCharacterJson(parsed) {
    if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) {
        throw new Error('Expected a JSON object');
    }
    if (parsed.character && typeof parsed.character === 'object' && !Array.isArray(parsed.character)) {
        return {
            body: parsed.character,
            editingContext: parsed.editing_context || parsed.world_id || null,
            charId: parsed.char_id || null,
        };
    }
    if (parsed.entries && typeof parsed.entries === 'object' && !Array.isArray(parsed.entries)) {
        const keys = Object.keys(parsed.entries);
        if (!keys.length) throw new Error('No entries in import');
        const kid = keys[0];
        const val = parsed.entries[kid];
        if (!val || typeof val !== 'object' || Array.isArray(val)) {
            throw new Error('Invalid entry in import');
        }
        return { body: val, charId: kid };
    }
    return { body: parsed };
}

/** Studio character export envelope (round-trip with unwrapImportedCharacterJson). */
export function buildCharacterExportDocument({ charId, editingContext, body }) {
    return {
        format: 'etchr',
        version: 1,
        char_id: charId || null,
        editing_context: editingContext || 'standalone',
        character: body,
    };
}
