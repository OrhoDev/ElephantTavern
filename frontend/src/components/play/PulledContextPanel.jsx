/** Readable view of NCE + referenced-entity context pulled into the narrator prompt. */

import {
    parseActiveEntityCards,
    parseReferencedEntityLines,
    stripTagBlock,
} from '../../utils/pulledContextParse';

function tierLabel(hit) {
    const sal = Number(hit?.salience);
    if (Number.isFinite(sal)) {
        if (sal >= 0.8) return 'immediate';
        if (sal >= 0.4) return 'context';
        return 'background';
    }
    const ht = String(hit?.hit_type || '').trim().toLowerCase();
    if (ht.includes('intent') || ht.includes('direct')) return 'direct';
    if (ht.includes('graph')) return 'graph';
    return ht || 'lore';
}

function ContextCard({ kind, title, meta, body, fields = [] }) {
    if (!body && !title && !fields.length) return null;
    return (
        <article className={`pulled-context-card pulled-context-card--${kind}`}>
            <header className="pulled-context-card__head">
                <span className="pulled-context-card__kind">{kind}</span>
                <strong className="pulled-context-card__title">{title}</strong>
                {meta ? <span className="pulled-context-card__meta">{meta}</span> : null}
            </header>
            {fields.length > 0 ? (
                <dl className="pulled-context-fields">
                    {fields.map((field, idx) => (
                        <div key={`${field.label}-${idx}`} className="pulled-context-field">
                            {field.label ? (
                                <dt className="pulled-context-field__label">{field.label}</dt>
                            ) : null}
                            <dd className="pulled-context-field__value">{field.value}</dd>
                        </div>
                    ))}
                </dl>
            ) : body ? (
                <p className="pulled-context-card__body">{body}</p>
            ) : null}
        </article>
    );
}

export default function PulledContextPanel({ diagnostics }) {
    if (!diagnostics || typeof diagnostics !== 'object') return null;

    const nce = diagnostics.nce || {};
    const ref = diagnostics.referenced_entities || {};
    const blocks = diagnostics.prompt_blocks || {};
    const nceSelected = Array.isArray(nce.selected) ? nce.selected : [];
    const refHits = Array.isArray(ref.hits) ? ref.hits : [];
    const intentForced = Array.isArray(nce.intent_forced) ? nce.intent_forced : [];
    const keywordHits = Array.isArray(nce.keyword_hits) ? nce.keyword_hits : [];

    const activeCards = parseActiveEntityCards(blocks.active_entities);
    const referencedCards = parseReferencedEntityLines(blocks.referenced_entities);
    const immediateLore = stripTagBlock(blocks.immediate_lore);
    const worldContext = stripTagBlock(blocks.world_context);

    const hasNce = nceSelected.length > 0 || intentForced.length > 0 || keywordHits.length > 0 || immediateLore;
    const hasRef = refHits.length > 0 || referencedCards.length > 0;
    const hasActive = activeCards.length > 0;
    const hasWorld = Boolean(worldContext);

    if (!hasNce && !hasRef && !hasActive && !hasWorld) {
        return (
            <section className="analyst-section pulled-context">
                <header className="analyst-header">
                    <span className="analyst-title">Pulled context</span>
                </header>
                <div className="analyst-muted">No lore or off-scene entity blurbs were injected this turn.</div>
            </section>
        );
    }

    return (
        <section className="analyst-section pulled-context">
            <header className="analyst-header">
                <span className="analyst-title">Pulled context</span>
                <span className="analyst-status status-ok">
                    {[hasNce && 'NCE', hasRef && 'refs', hasActive && 'scene'].filter(Boolean).join(' · ')}
                </span>
            </header>

            {hasActive ? (
                <div className="pulled-context-group">
                    <h4 className="pulled-context-group__label">In scene</h4>
                    <div className="pulled-context-cards">
                        {activeCards.map((card) => (
                            <ContextCard
                                key={card.title}
                                kind="active"
                                title={card.title}
                                fields={card.fields}
                                body={card.body}
                            />
                        ))}
                    </div>
                </div>
            ) : null}

            {hasNce ? (
                <div className="pulled-context-group">
                    <h4 className="pulled-context-group__label">NCE lore</h4>
                    {(intentForced.length > 0 || keywordHits.length > 0) ? (
                        <div className="pulled-context-tags">
                            {intentForced.map((id) => (
                                <span key={`if-${id}`} className="pulled-context-tag pulled-context-tag--forced">
                                    intent: {id}
                                </span>
                            ))}
                            {keywordHits.map((id) => (
                                <span key={`kh-${id}`} className="pulled-context-tag">
                                    keyword: {id}
                                </span>
                            ))}
                        </div>
                    ) : null}
                    <div className="pulled-context-cards">
                        {nceSelected.map((hit) => (
                            <ContextCard
                                key={`${hit.entry_id}-${hit.chunk_id}`}
                                kind="nce"
                                title={hit.title || hit.entry_id || 'Lore entry'}
                                meta={[
                                    tierLabel(hit),
                                    hit.tokens != null ? `${hit.tokens} tok` : '',
                                    hit.salience != null ? `sal ${hit.salience}` : '',
                                ].filter(Boolean).join(' · ')}
                            />
                        ))}
                    </div>
                    {immediateLore ? (
                        <details className="diag-details pulled-context-details">
                            <summary>Immediate lore text</summary>
                            <pre className="raw-model-output__stage">{immediateLore}</pre>
                        </details>
                    ) : null}
                </div>
            ) : null}

            {hasRef ? (
                <div className="pulled-context-group">
                    <h4 className="pulled-context-group__label">Referenced (off-scene)</h4>
                    <div className="pulled-context-cards">
                        {refHits.map((hit, idx) => {
                            const line = String(hit.line || '').replace(/^\[[^\]]+\]\s*/, '').trim();
                            const title = hit.matched || hit.id || hit.kind || `hit ${idx + 1}`;
                            const meta = [
                                hit.kind,
                                hit.source,
                                hit.score != null ? `score ${Number(hit.score).toFixed(2)}` : '',
                            ].filter(Boolean).join(' · ');
                            return (
                                <ContextCard
                                    key={`${hit.kind}-${hit.id}-${idx}`}
                                    kind={String(hit.kind || 'ref')}
                                    title={title}
                                    meta={meta}
                                    body={line}
                                />
                            );
                        })}
                        {!refHits.length && referencedCards.map((card) => (
                            <ContextCard
                                key={`${card.kind}-${card.title}`}
                                kind={card.kind}
                                title={card.title}
                                body={card.body}
                            />
                        ))}
                    </div>
                </div>
            ) : null}

            {hasWorld ? (
                <details className="diag-details pulled-context-details">
                    <summary>World context block</summary>
                    <pre className="raw-model-output__stage">{worldContext}</pre>
                </details>
            ) : null}

            {ref.enabled === false && ref.reason ? (
                <div className="analyst-muted">Referenced entities: {ref.reason}</div>
            ) : null}
        </section>
    );
}
