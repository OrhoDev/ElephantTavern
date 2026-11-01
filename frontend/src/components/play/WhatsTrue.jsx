/** Read-only ledger. Rewind is the undo. */

export default function WhatsTrue({ ledger = null, pending = false }) {
    const cards = Array.isArray(ledger?.cards) ? ledger.cards : [];
    const relations = Array.isArray(ledger?.relations) ? ledger.relations : [];
    const knowledge = Array.isArray(ledger?.knowledge) ? ledger.knowledge : [];
    const secrets = Array.isArray(ledger?.secrets) ? ledger.secrets : [];
    const commitments = Array.isArray(ledger?.commitments) ? ledger.commitments : [];
    const frozen = Boolean(ledger?.frozen);
    const waiting = pending || Boolean(ledger?.pending);
    const empty = !cards.length && !relations.length && !knowledge.length && !secrets.length && !commitments.length;

    return (
        <section className="whats-true" aria-label="What's true">
            <div className="wing-subhead">What's true</div>
            {frozen ? <p className="wing-muted">Ledger frozen</p> : null}
            {waiting ? <p className="wing-muted">Not committed yet</p> : null}
            {empty && !waiting && !frozen ? <p className="wing-muted">Nothing committed yet.</p> : null}
            {cards.map((card) => {
                const bits = [card.label];
                if (card.material) bits.push(card.material);
                if (card.holder) bits.push(`held by ${card.holder}`);
                const alias = (card.aliases || []).filter(Boolean).join(', ');
                const absent = (card.absent || []).filter(Boolean);
                return (
                    <p key={`card-${card.label}-${card.turn || 0}`} className="wing-muted">
                        {bits.join(' · ')}
                        {alias ? ` · also ${alias}` : ''}
                        {card.turn ? ` · turn ${card.turn}` : ''}
                        {absent.length ? ` · ${absent.join(', ')} not there` : ''}
                    </p>
                );
            })}
            {relations.map((row, i) => (
                <p key={`rel-${i}`} className="wing-muted">
                    {row.subject} {row.predicate} {row.object}
                    {row.visibility ? ` · ${row.visibility}` : ''}
                    {row.memo ? ` — ${row.memo}` : ''}
                    {row.turn ? ` · turn ${row.turn}` : ''}
                </p>
            ))}
            {knowledge.map((row, i) => (
                <p key={`know-${i}`} className="wing-muted">
                    {row.entity}: {row.topic} = {row.value}
                    {row.turn ? ` · turn ${row.turn}` : ''}
                </p>
            ))}
            {secrets.map((row) => (
                <p key={`sec-${row.id}`} className="wing-muted">
                    {row.id} known by {(row.known_by || []).join(', ') || 'no one'}
                </p>
            ))}
            {commitments.map((row, i) => (
                <p key={`p-${i}`} className="wing-muted">
                    {row.who ? `${row.who} promised ` : 'Promised '}
                    {row.what}
                    {row.status ? ` · ${row.status}` : ''}
                </p>
            ))}
        </section>
    );
}
