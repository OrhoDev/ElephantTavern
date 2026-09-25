/** Structured character agendas (Goals upgrade in place). */

export function clampAgendaPriority(value) {
    const n = Number.parseInt(value, 10);
    if (!Number.isFinite(n)) return 3;
    return Math.min(5, Math.max(1, n));
}

const AGENDA_KEY_RE = /^[a-z][a-z0-9_]{0,79}$/;

export function normalizeAgendaKey(raw) {
    const s = String(raw || '').trim().toLowerCase();
    if (!s) return '';
    const key = s.replace(/[^a-z0-9_]+/g, '_').replace(/_+/g, '_').replace(/^_|_$/g, '');
    if (!key) return '';
    const withAlpha = /^[a-z]/.test(key) ? key : `g_${key}`;
    const clipped = withAlpha.slice(0, 80);
    return AGENDA_KEY_RE.test(clipped) ? clipped : '';
}

export function agendasFromJson(parsed) {
    const p = parsed && typeof parsed === 'object' ? parsed : {};
    if (Array.isArray(p.agendas) && p.agendas.length) {
        return p.agendas
            .map((row) => ({
                goal: String(row?.goal || '').trim(),
                priority: clampAgendaPriority(row?.priority),
                blocking_condition: String(row?.blocking_condition || '').trim(),
                agenda_key: normalizeAgendaKey(row?.agenda_key),
                requires_agenda_key: normalizeAgendaKey(row?.requires_agenda_key),
            }))
            .filter((row) => row.goal);
    }
    const goals = Array.isArray(p.goals) ? p.goals : [];
    return goals
        .map((goal) => ({
            goal: String(goal || '').trim(),
            priority: 3,
            blocking_condition: '',
        }))
        .filter((row) => row.goal);
}

export function serializeAgendas(agendas) {
    return (agendas || [])
        .filter((row) => row?.goal && String(row.goal).trim())
        .map((row) => {
            const out = {
                goal: String(row.goal).trim(),
                priority: clampAgendaPriority(row.priority),
            };
            const block = String(row.blocking_condition || '').trim();
            if (block) out.blocking_condition = block;
            const key = normalizeAgendaKey(row.agenda_key);
            if (key) out.agenda_key = key;
            const prereq = normalizeAgendaKey(row.requires_agenda_key);
            if (prereq) out.requires_agenda_key = prereq;
            return out;
        });
}

export function deriveGoalsFromAgendas(agendas) {
    return serializeAgendas(agendas).map((row) => row.goal);
}
