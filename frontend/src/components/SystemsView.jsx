import { useMemo } from 'react';

function mapChars(chars = []) {
    const m = {};
    chars.forEach((c) => {
        const key = (c?.name || '').toLowerCase();
        if (key) m[key] = c;
    });
    return m;
}

function computeDeltas(prevChars = [], currChars = []) {
    const prev = mapChars(prevChars);
    const curr = mapChars(currChars);
    const keys = Array.from(new Set([...Object.keys(prev), ...Object.keys(curr)]));
    const out = [];

    keys.forEach((k) => {
        const a = prev[k];
        const b = curr[k];
        if (!a && b) {
            out.push({ name: b.name, type: 'spawned', text: `${b.name} entered scene.` });
            return;
        }
        if (a && !b) {
            out.push({ name: a.name, type: 'removed', text: `${a.name} removed from scene.` });
            return;
        }
        if (!a || !b) return;

        const aStats = a.state?.stats || {};
        const bStats = b.state?.stats || {};
        const hpDiff = Number(bStats.hp ?? 0) - Number(aStats.hp ?? 0);
        const enDiff = Number(bStats.energy ?? 0) - Number(aStats.energy ?? 0);
        if (hpDiff !== 0) out.push({ name: b.name, type: 'hp', text: `${b.name} HP ${hpDiff > 0 ? '+' : ''}${hpDiff}` });
        if (enDiff !== 0) out.push({ name: b.name, type: 'energy', text: `${b.name} CE ${enDiff > 0 ? '+' : ''}${enDiff}` });

        const aCond = new Set(a.state?.conditions || []);
        const bCond = new Set(b.state?.conditions || []);
        bCond.forEach((cond) => {
            if (!aCond.has(cond)) out.push({ name: b.name, type: 'condition+', text: `${b.name} gained condition: ${cond}` });
        });
        aCond.forEach((cond) => {
            if (!bCond.has(cond)) out.push({ name: b.name, type: 'condition-', text: `${b.name} cleared condition: ${cond}` });
        });
    });

    return out;
}

function stageStatus(d = {}) {
    if (d.command_mode) return ['command', 'skipped', 'skipped', 'skipped'];
    const validation = d.validation_verdict ? 'ok' : 'unknown';
    const decision = d.npc_decisions_parsed ? 'ok' : 'fallback';
    const retrieval = d.retrieval?.path || 'unknown';
    const narration = d.raw_response ? 'ok' : 'missing';
    return [validation, decision, retrieval, narration];
}

function pill(text, tone = 'neutral') {
    const colors = {
        neutral: ['#121212', '#333', '#cfcfcf'],
        good: ['#0d140d', '#274227', '#9be29b'],
        warn: ['#17130d', '#4a3f26', '#e7cf97'],
        bad: ['#1a0f10', '#4a2628', '#f0a0a8'],
        info: ['#0f131a', '#2a3c57', '#9ec7ff'],
    };
    const [bg, bd, fg] = colors[tone] || colors.neutral;
    return (
        <span style={{ background: bg, border: `1px solid ${bd}`, color: fg, fontSize: '.62rem', padding: '.2rem .42rem', letterSpacing: '.08em', textTransform: 'uppercase' }}>
            {text}
        </span>
    );
}

export default function SystemsView({ turns = [], eventLog = [], loading = false, scene = '' }) {
    const cards = useMemo(() => {
        return turns.map((t, i) => {
            const prev = turns[i - 1];
            const deltas = computeDeltas(prev?.characters || [], t?.characters || []);
            const d = t?.diagnostics || {};
            const statuses = stageStatus(d);
            return { i, t, d, deltas, statuses };
        });
    }, [turns]);

    const last = cards[cards.length - 1];
    const lastD = last?.d || {};
    const sessionPrompt = Number(lastD?.token_totals_session?.prompt || 0);
    const sessionCompletion = Number(lastD?.token_totals_session?.completion || 0);

    return (
        <div style={{ maxWidth: 1160, margin: '0 auto', display: 'grid', gap: '.9rem', paddingBottom: '1rem' }}>
            <div style={{ border: '2px solid #3a3a3a', background: '#16161d', padding: '.9rem 1rem' }}>
                <div style={{ color: '#9a9a9a', fontSize: '.62rem', letterSpacing: '.14em', textTransform: 'uppercase', marginBottom: '.35rem' }}>ElephantTavern · systems</div>
                <div style={{ color: '#e8e8e8', fontSize: '1.05rem', marginBottom: '.55rem' }}>
                    Scene: <strong>{scene || 'N/A'}</strong> | Turns: <strong>{turns.length}</strong>
                </div>
                <div style={{ display: 'flex', flexWrap: 'wrap', gap: '.4rem' }}>
                    {pill(`RAG: ${lastD?.retrieval?.path || 'N/A'}`, 'info')}
                    {pill(`RAG MODE: ${lastD?.retrieval?.mode || 'N/A'}`, 'info')}
                    {pill(`DIALOGUE BANK: ${lastD?.dialogue_bank?.selected_count ?? 0} selected`, 'warn')}
                    {pill(`TOKENS (SESSION): ${sessionPrompt + sessionCompletion}`, 'neutral')}
                    {lastD?.truth_checks?.enabled === false
                        ? pill('TRUTH CHECKS: OFF', 'neutral')
                        : lastD?.truth_checks && !lastD.truth_checks.ok
                          ? pill(`GROUNDING: ${lastD.truth_checks.violations?.length || 0} ISSUE(S)`, 'bad')
                          : lastD?.truth_checks
                            ? pill('GROUNDING: OK', 'good')
                            : null}
                    {loading ? pill('TURN IN PROGRESS', 'warn') : pill('IDLE', 'good')}
                </div>
            </div>

            {cards.length === 0 && (
                <div style={{ border: '2px dashed #222', color: '#6a6a6a', textTransform: 'uppercase', letterSpacing: '.15em', padding: '1.4rem', textAlign: 'center' }}>
                    No system trace yet.
                </div>
            )}

            {cards.slice().reverse().map(({ i, t, d, deltas, statuses }) => (
                <div key={i} style={{ border: '1px solid #1d1d1d', background: '#0d0d0d', padding: '.85rem .95rem' }}>
                    <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '.45rem' }}>
                        <div style={{ color: '#d8d8d8', fontSize: '.9rem' }}>
                            Turn {t?.turn_count ?? i + 1}
                        </div>
                        <div style={{ display: 'flex', gap: '.35rem' }}>
                            {pill(`validation:${statuses[0]}`, statuses[0] === 'ok' ? 'good' : 'warn')}
                            {pill(`decision:${statuses[1]}`, statuses[1] === 'ok' ? 'good' : 'warn')}
                            {pill(`retrieval:${statuses[2]}`, statuses[2].includes('fallback') ? 'warn' : 'info')}
                            {pill(`narration:${statuses[3]}`, statuses[3] === 'ok' ? 'good' : 'bad')}
                            {d?.truth_checks?.enabled === false
                                ? pill('truth:off', 'neutral')
                                : d?.truth_checks && !d.truth_checks.ok
                                  ? pill(`truth:${d.truth_checks.violations?.length || 0}`, 'bad')
                                  : d?.truth_checks
                                    ? pill('truth:ok', 'good')
                                    : null}
                        </div>
                    </div>

                    <div style={{ color: '#8d8d8d', fontSize: '.66rem', letterSpacing: '.08em', marginBottom: '.35rem' }}>
                        input: {d?.user_input || t?.user_input || '[command]'} | tier: {d?.tier || 'N/A'} | verdict: {d?.validation_verdict || 'N/A'}
                    </div>

                    <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '.55rem' }}>
                        <div style={{ border: '1px solid #1d1d1d', padding: '.5rem' }}>
                            <div style={{ color: '#9e9e9e', fontSize: '.62rem', textTransform: 'uppercase', letterSpacing: '.12em', marginBottom: '.3rem' }}>Retrieval</div>
                            <div style={{ color: '#cfcfcf', fontSize: '.8rem' }}>
                                path: {d?.retrieval?.path || 'N/A'}<br />
                                mode: {d?.retrieval?.mode || 'N/A'}<br />
                                selected: {d?.retrieval?.selected_count ?? 0}<br />
                                permission rejects: {d?.retrieval?.permission_rejections ?? 0}
                            </div>
                        </div>

                        <div style={{ border: '1px solid #1d1d1d', padding: '.5rem' }}>
                            <div style={{ color: '#9e9e9e', fontSize: '.62rem', textTransform: 'uppercase', letterSpacing: '.12em', marginBottom: '.3rem' }}>Dialogue Bank</div>
                            <div style={{ color: '#cfcfcf', fontSize: '.8rem' }}>
                                loaded: {d?.dialogue_bank?.entries_loaded ?? 0}<br />
                                selected: {d?.dialogue_bank?.selected_count ?? 0}<br />
                                errors: {d?.dialogue_bank?.validation_errors?.length ?? 0}
                            </div>
                        </div>
                    </div>

                    <div style={{ border: '1px solid #1d1d1d', marginTop: '.55rem', padding: '.5rem' }}>
                        <div style={{ color: '#9e9e9e', fontSize: '.62rem', textTransform: 'uppercase', letterSpacing: '.12em', marginBottom: '.3rem' }}>
                            Context Used This Turn
                        </div>
                        <div style={{ color: '#cfcfcf', fontSize: '.8rem', display: 'grid', gap: '.25rem' }}>
                            {(d?.retrieval?.selected || []).length > 0 ? (
                                (d.retrieval.selected || []).slice(0, 6).map((src, idx) => (
                                    <div key={`src-${idx}`}>
                                        - [{src?.source_type || 'source'}] {src?.title || src?.id || 'unknown'} ({src?.score ?? 'n/a'})
                                    </div>
                                ))
                            ) : (
                                <div style={{ color: '#777' }}>- Retrieval: none selected</div>
                            )}
                            {(d?.dialogue_bank?.selected || []).length > 0 ? (
                                (d.dialogue_bank.selected || []).slice(0, 4).map((ex, idx) => (
                                    <div key={`ex-${idx}`}>
                                        - [exchange] {ex?.id || 'unknown'} ({ex?.score ?? 'n/a'})
                                    </div>
                                ))
                            ) : (
                                <div style={{ color: '#777' }}>- Dialogue examples: none selected</div>
                            )}
                        </div>
                    </div>

                    <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '.55rem', marginTop: '.55rem' }}>
                        <div style={{ border: '1px solid #1d1d1d', padding: '.5rem' }}>
                            <div style={{ color: '#9e9e9e', fontSize: '.62rem', textTransform: 'uppercase', letterSpacing: '.12em', marginBottom: '.3rem' }}>Analyst Pipeline</div>
                            {d?.analyst_pipeline?.status === 'completed' ? (
                                <div style={{ color: '#cfcfcf', fontSize: '.8rem' }}>
                                    Relevant: {String(d.analyst_pipeline.classification?.state_relevant)}<br />
                                    Extractions: {d.analyst_pipeline.extractions?.length || 0}<br />
                                    {d.analyst_pipeline.extractions?.slice(0, 3).map((ex, j) => (
                                        <div key={j} style={{ fontSize: '.7rem', color: ex.committed ? '#4ade80' : '#f87171', marginTop: '.2rem' }}>
                                            • {ex.entity}.{ex.attribute} → {String(ex.new_value)} [{ex.validation_status}]
                                        </div>
                                    ))}
                                </div>
                            ) : (
                                <div style={{ color: '#777', fontSize: '.78rem' }}>{d?.analyst_pipeline?.status || 'Skipped'}</div>
                            )}
                        </div>

                        <div style={{ border: '1px solid #1d1d1d', padding: '.5rem' }}>
                            <div style={{ color: '#9e9e9e', fontSize: '.62rem', textTransform: 'uppercase', letterSpacing: '.12em', marginBottom: '.3rem' }}>Agenda Ticks</div>
                            {d?.agenda_tick?.length > 0 ? (
                                <div style={{ color: '#cfcfcf', fontSize: '.8rem' }}>
                                    {d.agenda_tick.slice(0, 4).map((ag, j) => (
                                        <div key={j} style={{ fontSize: '.7rem', marginBottom: '.2rem' }}>
                                            • {ag.entity}: {(ag.new_progress * 100).toFixed(0)}% {ag.resolved ? '[RESOLVED]' : ''}
                                            {ag.offscreen_event && <div style={{ color: '#f87171', fontSize: '.65rem', marginLeft: '.5rem' }}>Off-screen act: {ag.offscreen_event.slice(0, 40)}...</div>}
                                        </div>
                                    ))}
                                </div>
                            ) : (
                                <div style={{ color: '#777', fontSize: '.78rem' }}>No agenda evaluations.</div>
                            )}
                        </div>
                    </div>

                    <div style={{ border: '1px solid #1d1d1d', marginTop: '.55rem', padding: '.5rem' }}>
                        <div style={{ color: '#9e9e9e', fontSize: '.62rem', textTransform: 'uppercase', letterSpacing: '.12em', marginBottom: '.3rem' }}>State Deltas</div>
                        {deltas.length === 0 ? (
                            <div style={{ color: '#777', fontSize: '.78rem' }}>No tracked deltas for this turn.</div>
                        ) : (
                            <div style={{ display: 'grid', gap: '.25rem' }}>
                                {deltas.slice(0, 8).map((x, j) => (
                                    <div key={j} style={{ color: '#d0d0d0', fontSize: '.8rem' }}>- {x.text}</div>
                                ))}
                            </div>
                        )}
                    </div>
                </div>
            ))}

            <div style={{ border: '1px solid #3a3a3a', background: '#1a1a1d', padding: '.75rem .9rem' }}>
                <div style={{ color: '#9e9e9e', fontSize: '.62rem', textTransform: 'uppercase', letterSpacing: '.12em', marginBottom: '.3rem' }}>Event Log Snapshot</div>
                <div style={{ color: '#cfcfcf', fontSize: '.82rem', maxHeight: 180, overflowY: 'auto' }}>
                    {(eventLog || []).slice(-12).reverse().map((e, i) => (
                        <div key={i} style={{ marginBottom: '.2rem' }}>
                            T{e.turn} [{e.type}] {e.character ? `${e.character}: ` : ''}{e.detail}
                        </div>
                    ))}
                    {(!eventLog || eventLog.length === 0) && <div style={{ color: '#777' }}>No events yet.</div>}
                </div>
            </div>
        </div>
    );
}
