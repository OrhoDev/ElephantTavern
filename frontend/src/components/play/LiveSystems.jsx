/** Host live inspector. Projection only — never secret bodies. */

function chips(items) {
    return (Array.isArray(items) ? items : []).filter((x) => String(x || '').trim());
}

function Line({ children }) {
    return <p className="wing-muted live-systems__line">{children}</p>;
}

function Section({ title, children, empty }) {
    return (
        <div className="live-systems__block">
            <div className="wing-subhead">{title}</div>
            {empty ? <p className="wing-muted">Quiet.</p> : children}
        </div>
    );
}

export default function LiveSystems({ systems = null, diagnostics = null }) {
    const diag = diagnostics && typeof diagnostics === 'object' ? diagnostics : {};
    const snap = systems && typeof systems === 'object' ? systems : {};
    const social = snap.social || {};
    const take = social.take || diag.social_take || {};
    const analyst = snap.analyst || {};
    const skip = diag.analyst_skip || {};
    const occupancy = snap.occupancy || {};
    const retrieval = snap.retrieval || {};
    const secrets = Array.isArray(snap.secrets) ? snap.secrets : [];
    const privateRels = Array.isArray(snap.private_relations) ? snap.private_relations : [];
    const toggles = snap.toggles && typeof snap.toggles === 'object' ? snap.toggles : {};
    const onToggles = Object.entries(toggles).filter(([, on]) => on).map(([k]) => k);
    const offToggles = Object.entries(toggles).filter(([, on]) => !on).map(([k]) => k);
    const skipped = analyst.skipped ?? skip.skipped;
    const skipReason = analyst.reason || skip.reason || '';
    const raw = take.raw || 'none';
    const kept = take.kept || 'none';
    const vetoed = Boolean(take.vetoed) || (raw !== kept);
    const applied = take.applied;
    const appliedLabel = applied && typeof applied === 'object'
        ? [applied.op, applied.what || applied.id].filter(Boolean).join(' ')
        : (typeof applied === 'string' ? applied : '');
    const facts = chips(social.facts);
    const legal = chips(social.legal);
    const illegal = chips(social.illegal);
    const notTrue = chips(social.not_true);
    const present = chips(occupancy.present);
    const arrived = chips(occupancy.arrived);
    const departed = chips(occupancy.departed);
    const nce = chips(retrieval.nce_titles);
    const empty = !snap.profile && !diag.social_take && !secrets.length && !present.length;

    if (empty) {
        return (
            <section className="live-systems" aria-label="Live systems">
                <div className="wing-subhead">Live systems</div>
                <p className="wing-muted">No live snapshot yet. Play a turn.</p>
            </section>
        );
    }

    return (
        <section className="live-systems" aria-label="Live systems">
            <div className="wing-subhead">Live systems</div>
            <Line>
                {snap.profile || 'adaptive'}
                {snap.dpr_mode ? ` · ${snap.dpr_mode}` : ''}
                {snap.combat_active ? ' · combat' : ''}
            </Line>
            {onToggles.length ? <Line>On: {onToggles.join(', ')}</Line> : null}
            {offToggles.length ? <Line>Off: {offToggles.join(', ')}</Line> : null}

            <Section title="Social stage" empty={!social.enabled && !facts.length && raw === 'none'}>
                <Line>
                    {social.enabled ? (social.quiet ? 'On, quiet' : 'On') : 'Off'}
                    {` · take ${kept}`}
                    {vetoed ? ` · vetoed ${raw}` : raw !== 'none' && raw === kept ? '' : ''}
                    {appliedLabel ? ` · ${appliedLabel}` : ''}
                </Line>
                {facts.map((fact) => <Line key={fact}>{fact}</Line>)}
                {legal.length ? <Line>Legal: {legal.join(', ')}</Line> : null}
                {illegal.length ? <Line>Illegal: {illegal.join(', ')}</Line> : null}
                {notTrue.length ? <Line>Not true: {notTrue.join(', ')}</Line> : null}
            </Section>

            <Section title="Analyst" empty={false}>
                <Line>
                    {skipped ? `Skipped${skipReason ? ` · ${skipReason}` : ''}` : 'Will write'}
                    {analyst.material ? ` · material${analyst.material_reason ? ` (${analyst.material_reason})` : ''}` : ''}
                </Line>
            </Section>

            <Section title="Secrets firewall" empty={!secrets.length}>
                {secrets.map((row) => (
                    <Line key={row.id}>
                        {row.id}
                        {row.player_knows ? ' · player knows' : ' · player does not know'}
                        {row.guarded ? ' · guarded' : ''}
                        {row.holders?.length ? ` · holders ${row.holders.join(', ')}` : ''}
                    </Line>
                ))}
            </Section>

            <Section title="Private relations" empty={!privateRels.length}>
                {privateRels.map((row, i) => (
                    <Line key={`${row.holder}-${i}`}>
                        {row.holder}: {row.predicate} {row.object}
                        {row.visibility ? ` · ${row.visibility}` : ''}
                        {row.memo ? ` — ${row.memo}` : ''}
                    </Line>
                ))}
            </Section>

            <Section title="Occupancy" empty={!present.length && !occupancy.reason}>
                <Line>
                    {occupancy.scene || 'No scene'}
                    {occupancy.encounters_on === false ? ' · arrivals off' : ''}
                    {occupancy.reason ? ` · ${occupancy.reason}` : ''}
                </Line>
                {present.length ? <Line>Here: {present.join(', ')}</Line> : null}
                {arrived.length ? <Line>Arrived: {arrived.join(', ')}</Line> : null}
                {departed.length ? <Line>Left: {departed.join(', ')}</Line> : null}
            </Section>

            <Section title="Retrieval" empty={!retrieval.memory_hits && !retrieval.recall_hits && !nce.length}>
                <Line>
                    Memory {retrieval.memory_hits || 0}
                    {` · recall ${retrieval.recall_hits || 0}`}
                </Line>
                {nce.length ? <Line>Lore: {nce.join(', ')}</Line> : null}
            </Section>
        </section>
    );
}
