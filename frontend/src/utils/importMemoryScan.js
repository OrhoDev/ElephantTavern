const POLL_MS = 800;
const POLL_MAX = 400;

function sleep(ms) {
    return new Promise((resolve) => setTimeout(resolve, ms));
}

function detailFrom(data, fallback) {
    if (typeof data?.detail === 'string' && data.detail.trim()) return data.detail;
    if (typeof data?.error === 'string' && data.error.trim()) return data.error;
    return fallback;
}

export async function startImportMemoryScan(apiBase, sessionId) {
    const base = String(apiBase || '').replace(/\/$/, '');
    const sid = encodeURIComponent(String(sessionId || '').trim());
    const r = await fetch(`${base}/api/import/chat/${sid}/memory-scan`, { method: 'POST' });
    const data = await r.json().catch(() => ({}));
    if (!r.ok) {
        throw new Error(detailFrom(data, `HTTP ${r.status}`));
    }
    return data;
}

export async function getImportMemoryScan(apiBase, sessionId) {
    const base = String(apiBase || '').replace(/\/$/, '');
    const sid = encodeURIComponent(String(sessionId || '').trim());
    const r = await fetch(`${base}/api/import/chat/${sid}/memory-scan`);
    const data = await r.json().catch(() => ({}));
    if (r.status === 404) return null;
    if (!r.ok) {
        throw new Error(detailFrom(data, `HTTP ${r.status}`));
    }
    return data;
}

export async function pollImportMemoryScan(apiBase, sessionId) {
    for (let i = 0; i < POLL_MAX; i += 1) {
        const job = await getImportMemoryScan(apiBase, sessionId);
        const status = String(job?.status || '');
        if (status === 'done' || status === 'failed' || status === 'cancelled') {
            return job;
        }
        await sleep(POLL_MS);
    }
    throw new Error('Memory scan timed out.');
}

export async function promptAndScanImportedChats(apiBase, sessions, { confirm, notify } = {}) {
    const rows = (Array.isArray(sessions) ? sessions : []).filter((s) => s && s.session_id);
    if (!rows.length || typeof confirm !== 'function') return;
    const n = rows.length;
    const names = rows
        .map((s) => String(s.char_name || s.label || '').trim())
        .filter(Boolean);
    const who = names.length === 1 ? names[0] : '';
    const ok = await confirm({
        title: n === 1
            ? 'Scan this chat into the character\'s private memory?'
            : `Scan ${n} chats into private memory?`,
        message: who
            ? `Builds private sandbox memory (notes, milestones, relations) from the ${who} history so Talk remembers. It does not set inventory, HP, injuries, or NPC mood. Uses your analyst model. Long chats can take a minute.`
            : 'Builds private sandbox memory (notes, milestones, relations) from the history so Talk remembers. It does not set inventory, HP, injuries, or NPC mood. Uses your analyst model. Long chats can take a minute.',
        confirmText: n === 1 ? 'Scan' : `Scan ${n}`,
        cancelText: 'Not now',
        type: 'info',
    });
    if (!ok) return;
    notify?.(n === 1 ? 'Scanning chat history…' : `Scanning ${n} chats…`, 'info');
    let failed = 0;
    let extracted = 0;
    for (const row of rows) {
        try {
            await startImportMemoryScan(apiBase, row.session_id);
            const job = await pollImportMemoryScan(apiBase, row.session_id);
            if (String(job?.status) === 'failed') {
                failed += 1;
                notify?.(String(job?.error || 'Memory scan failed.'), 'error');
            } else {
                extracted += Number(job?.extraction_count || 0);
            }
        } catch (err) {
            failed += 1;
            notify?.(String(err?.message || err), 'error');
        }
    }
    if (failed && failed === n) return;
    if (failed) {
        notify?.(`Finished with ${failed} scan error${failed === 1 ? '' : 's'}.`, 'warning');
        return;
    }
    notify?.(
        extracted
            ? `Memory scan finished (${extracted} note${extracted === 1 ? '' : 's'}).`
            : 'Memory scan finished.',
        'success',
    );
}
