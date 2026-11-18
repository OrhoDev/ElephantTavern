/** @typedef {{ title: string, first_message: string, context: string, scenario?: string, location?: string, characters?: string[] }} StartingScenario */

/** @param {unknown} raw */
export function normalizeScenarioCharacters(raw) {
    if (typeof raw === 'string') {
        return raw.split(',').map((part) => part.trim()).filter(Boolean);
    }
    if (!Array.isArray(raw)) return [];
    const out = [];
    const seen = new Set();
    raw.forEach((item) => {
        let name = '';
        if (typeof item === 'string') name = item.trim();
        else if (item && typeof item === 'object') {
            name = String(item.name || item.char_key || item.id || '').trim();
        }
        if (!name) return;
        const key = name.toLowerCase();
        if (seen.has(key)) return;
        seen.add(key);
        out.push(name);
    });
    return out;
}

/** @param {unknown} item */
function scenarioExtras(item) {
    if (!item || typeof item !== 'object') return {};
    const extras = {};
    const location = String(item.location || '').trim();
    if (location) extras.location = location;
    const characters = normalizeScenarioCharacters(item.characters);
    if (characters.length) extras.characters = characters;
    return extras;
}

/** @param {unknown} item */
function legacyBlob(item) {
    if (typeof item === 'string') return item.trim();
    if (!item || typeof item !== 'object') return '';
    return String(item.scenario || item.scene || item.description || '').trim();
}

/** @param {unknown} item */
export function presetFirstMessage(item) {
    if (typeof item === 'string') return item.trim();
    if (!item || typeof item !== 'object') return '';
    const explicit = String(item.first_message || item.opening || '').trim();
    if (explicit) return explicit;
    return legacyBlob(item);
}

/** @param {unknown} item */
export function presetContext(item) {
    if (typeof item === 'string') return item.trim();
    if (!item || typeof item !== 'object') return '';
    if (Object.prototype.hasOwnProperty.call(item, 'context')) {
        return String(item.context || '').trim();
    }
    return legacyBlob(item);
}

function fingerprint(firstMessage, context) {
    return `${firstMessage}\n${context}`.trim().toLowerCase();
}

/** @returns {StartingScenario | null} */
export function normalizeScenarioEntry(raw) {
    if (typeof raw === 'string') {
        const text = raw.trim();
        if (!text) return null;
        return {
            title: 'Scenario',
            first_message: text,
            context: text,
            scenario: text,
        };
    }
    if (!raw || typeof raw !== 'object') return null;
    const first_message = presetFirstMessage(raw);
    const context = presetContext(raw);
    if (!first_message && !context) return null;
    const title = String(raw.title || raw.name || 'Scenario').trim() || 'Scenario';
    return {
        title,
        first_message,
        context,
        scenario: first_message || context,
        ...scenarioExtras(raw),
    };
}

/** @returns {StartingScenario[]} */
export function normalizeStartingScenarios(char) {
    const c = char && typeof char === 'object' ? char : {};
    /** @type {StartingScenario[]} */
    const out = [];
    const seen = new Set();

    const raw = c.starting_scenarios;
    if (Array.isArray(raw)) {
        raw.forEach((item, i) => {
            const norm = normalizeScenarioEntry(item);
            if (!norm) return;
            const key = fingerprint(norm.first_message, norm.context);
            if (!key || seen.has(key)) return;
            if (!norm.title || norm.title === 'Scenario') {
                norm.title = String(item?.title || item?.name || `Scenario ${i + 1}`).trim()
                    || `Scenario ${i + 1}`;
            }
            out.push(norm);
            seen.add(key);
        });
    }

    const legacy = String(c.scenario || '').trim();
    if (legacy) {
        const key = fingerprint(legacy, legacy);
        if (key && !seen.has(key)) {
            out.unshift({
                title: 'Default',
                first_message: legacy,
                context: legacy,
                scenario: legacy,
            });
            seen.add(key);
        }
    }

    return out;
}

/** @returns {StartingScenario[]} */
export function emptyStartingScenarioRow() {
    return [{ title: '', first_message: '', context: '', location: '', characters: [] }];
}

/** @param {unknown} rows */
export function sanitizeStartingScenariosForSave(rows) {
    if (!Array.isArray(rows)) return [];
    return rows
        .map((row, i) => {
            const norm = normalizeScenarioEntry(row);
            if (!norm) return null;
            const title = String(row?.title || norm.title || '').trim() || `Scenario ${i + 1}`;
            return {
                title,
                first_message: norm.first_message,
                context: norm.context,
                ...scenarioExtras(row),
            };
        })
        .filter(Boolean);
}
