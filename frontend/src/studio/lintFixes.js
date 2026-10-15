/** Shared world lint one-click fixes (World + Character editors). */

export const LINT_FIX_CODES = new Set([
    'technique_not_allowed',
    'item_not_allowed',
    'missing_technique',
    'missing_item',
]);

export function canFixLintIssue(issue) {
    if (!issue || !LINT_FIX_CODES.has(String(issue.code || ''))) return false;
    return Boolean(issue.technique_id || issue.item_id);
}

export function lintFixLabel(issue) {
    if (!issue) return '';
    if (issue.code === 'missing_technique' || issue.code === 'missing_item') {
        return `Create ${issue.technique_id || issue.item_id}`;
    }
    return `Add ${issue.technique_id || issue.item_id} to world`;
}

function humanizeId(id) {
    return String(id || '')
        .replace(/[-_]+/g, ' ')
        .replace(/\b\w/g, (c) => c.toUpperCase());
}

/**
 * @param {{ apiBase: string, worldId: string, issue: object, notify?: (msg: string, type?: string, ms?: number) => void }} opts
 * @param {() => Promise<void>} [afterSuccess] reload catalog / re-lint
 */
export async function fixLintIssue({ apiBase, worldId, issue, notify }, afterSuccess) {
    if (!worldId || !issue) return;
    const base = String(apiBase || '').replace(/\/$/, '');
    const code = String(issue.code || '');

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
        if (typeof afterSuccess === 'function') {
            await afterSuccess();
        }
    } catch (e) {
        notify?.(String(e?.message || e), 'error');
    }
}
