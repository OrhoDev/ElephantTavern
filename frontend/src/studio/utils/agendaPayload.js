/** Structured character agendas (Goals upgrade in place). */

export function clampAgendaPriority(value) {
    const n = Number.parseInt(value, 10);
    if (!Number.isFinite(n)) return 3;
    return Math.min(5, Math.max(1, n));
}

export function agendasFromJson(parsed) {
    const p = parsed && typeof parsed === 'object' ? parsed : {};
    if (Array.isArray(p.agendas) && p.agendas.length) {
        return p.agendas
            .map((row) => ({
                goal: String(row?.goal || '').trim(),
                priority: clampAgendaPriority(row?.priority),
                blocking_condition: String(row?.blocking_condition || '').trim(),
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
            return out;
        });
}

export function deriveGoalsFromAgendas(agendas) {
    return serializeAgendas(agendas).map((row) => row.goal);
}
