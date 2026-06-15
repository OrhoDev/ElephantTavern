/** @typedef {{ title: string, scenario: string }} StartingScenario */

/** @returns {StartingScenario[]} */
export function normalizeStartingScenarios(char) {
    const c = char && typeof char === 'object' ? char : {};
    /** @type {StartingScenario[]} */
    const out = [];
    const seen = new Set();

    const raw = c.starting_scenarios;
    if (Array.isArray(raw)) {
        raw.forEach((item, i) => {
            if (typeof item === 'string') {
                const scenario = item.trim();
                if (!scenario || seen.has(scenario)) return;
                out.push({ title: `Scenario ${i + 1}`, scenario });
                seen.add(scenario);
                return;
            }
            if (!item || typeof item !== 'object') return;
            const scenario = String(item.scenario || item.scene || item.description || '').trim();
            if (!scenario || seen.has(scenario)) return;
            const title = String(item.title || item.name || `Scenario ${i + 1}`).trim() || `Scenario ${i + 1}`;
            out.push({ title, scenario });
            seen.add(scenario);
        });
    }

    const legacy = String(c.scenario || '').trim();
    if (legacy && !seen.has(legacy)) {
        out.unshift({ title: 'Default', scenario: legacy });
    }

    return out;
}

/** @returns {StartingScenario[]} */
export function emptyStartingScenarioRow() {
    return [{ title: '', scenario: '' }];
}

/** @param {unknown} rows */
export function sanitizeStartingScenariosForSave(rows) {
    if (!Array.isArray(rows)) return [];
    return rows
        .map((row, i) => {
            if (!row || typeof row !== 'object') return null;
            const scenario = String(row.scenario || row.scene || '').trim();
            if (!scenario) return null;
            const title = String(row.title || '').trim() || `Scenario ${i + 1}`;
            return { title, scenario };
        })
        .filter(Boolean);
}
