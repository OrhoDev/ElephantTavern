/** Compact “what fed this turn” view for the Logs wing. */

import { useState } from 'react';
import {
    parseActiveEntityCards,
    parseReferencedEntityLines,
    stripTagBlock,
} from '../../utils/pulledContextParse';

function truncate(text, max = 90) {
    const t = String(text || '').replace(/\s+/g, ' ').trim();
    if (!t) return '';
    if (t.length <= max) return t;
    return `${t.slice(0, Math.max(1, max - 1))}…`;
}

function ExpandableSnippet({ title, meta, text, previewLen = 96 }) {
    const [open, setOpen] = useState(false);
    const full = String(text || '').replace(/\s+/g, ' ').trim();
    if (!title && !full) return null;
    const needsExpand = full.length > previewLen;
    const body = open || !needsExpand ? full : truncate(full, previewLen);

    return (
        <div className={`diag-snippet ${open ? 'is-open' : ''}`}>
            <div className="diag-snippet__head">
                {title ? <strong className="diag-snippet__title">{title}</strong> : null}
                {meta ? <span className="diag-snippet__meta">{meta}</span> : null}
            </div>
            {body ? <p className="diag-snippet__body">{body}</p> : null}
            {needsExpand ? (
                <button
                    type="button"
                    className="diag-snippet__more"
                    onClick={() => setOpen((v) => !v)}
                >
                    {open ? 'Less' : 'More'}
                </button>
            ) : null}
        </div>
    );
}

function humanTitle(raw) {
    const t = String(raw || '').trim();
    if (!t) return '';
    // Drop opaque ids like "T11 Lore 0" / entry keys from the visible title.
    if (/^t\d+/i.test(t)) return '';
    if (/lore\s*\d+/i.test(t)) return '';
    if (/^[a-z0-9_.:-]+$/i.test(t) && t.includes('_')) return '';
    return t;
}

function vitalsPreview(card) {
    const fields = Array.isArray(card?.fields) ? card.fields : [];
    const vitals = fields.find((f) => /vitals/i.test(f.label || ''));
    if (vitals?.value) return truncate(String(vitals.value), 64);
    return '';
}

function resolveRosterChar(name, characters = []) {
    const needle = String(name || '').trim().toLowerCase();
    if (!needle) return null;
    return (characters || []).find((c) => {
        const n = String(c?.name || '').trim().toLowerCase();
        const key = String(c?.char_key || c?.char_id || '').trim().toLowerCase();
        return n === needle || key === needle;
    }) || null;
}

export default function PulledContextPanel({
    diagnostics,
    characters = [],
    worldName = '',
    onOpenStudioCharacter,
    showVitals = false,
}) {
    if (!diagnostics || typeof diagnostics !== 'object') return null;

    const nce = diagnostics.nce || {};
    const ref = diagnostics.referenced_entities || {};
    const blocks = diagnostics.prompt_blocks || {};
    const memory = diagnostics.memory_retrieval || {};
    const recall = diagnostics.recall || {};
    const retrieval = diagnostics.retrieval || {};

    const nceSelected = Array.isArray(nce.selected) ? nce.selected : [];
    const refHits = Array.isArray(ref.hits) ? ref.hits : [];
    const memoryHits = Array.isArray(memory.hits) ? memory.hits : [];
    const recallHits = Array.isArray(recall.selected) ? recall.selected : [];
    const techHits = Array.isArray(retrieval.selected) ? retrieval.selected : [];

    const activeCards = parseActiveEntityCards(blocks.active_entities);
    const referencedCards = parseReferencedEntityLines(blocks.referenced_entities);
    const immediateLore = stripTagBlock(blocks.immediate_lore);
    const worldContext = stripTagBlock(blocks.world_context);
    const memoryBlock = stripTagBlock(blocks.memory_context);

    const openChar = (card) => {
        if (!onOpenStudioCharacter) return;
        const roster = resolveRosterChar(card.title, characters);
        const charId = roster?.char_key || roster?.char_id;
        if (!charId) return;
        onOpenStudioCharacter({
            charId: String(charId),
            worldId: String(roster?.world_id || worldName || 'standalone'),
            name: card.title,
        });
    };

    const hasScene = activeCards.length > 0;
    const hasTech = techHits.length > 0;
    const hasMemory = memoryHits.length > 0 || Boolean(memoryBlock);
    const hasRecall = recallHits.length > 0;
    const hasNce = nceSelected.length > 0 || Boolean(immediateLore);
    const hasRef = refHits.length > 0 || referencedCards.length > 0;
    const hasWorld = Boolean(worldContext);
    const hasAny = hasScene || hasTech || hasMemory || hasRecall || hasNce || hasRef || hasWorld;

    if (!hasAny) {
        return (
            <section className="analyst-section pulled-context">
                <header className="analyst-header">
                    <span className="analyst-title">What was brought back</span>
                </header>
                <div className="analyst-muted">Nothing extra was pulled into this turn.</div>
            </section>
        );
    }

    return (
        <section className="analyst-section pulled-context">
            <header className="analyst-header">
                <span className="analyst-title">What was brought back</span>
            </header>

            {hasMemory ? (
                <div className="pulled-context-group">
                    <h4 className="pulled-context-group__label">Earlier in this chat</h4>
                    {memory.broadened ? (
                        <p className="diag-meta wing-muted">Search was widened to find a match.</p>
                    ) : null}
                    <div className="diag-snippet-list">
                        {memoryHits.map((hit, idx) => (
                            <ExpandableSnippet
                                key={`${hit.id || idx}-${hit.turn_number || 0}`}
                                title={hit.turn_number != null ? `Turn ${hit.turn_number}` : (hit.type || 'Memory')}
                                text={hit.snippet || ''}
                            />
                        ))}
                        {!memoryHits.length && memoryBlock ? (
                            <ExpandableSnippet title="What came back" text={memoryBlock} previewLen={120} />
                        ) : null}
                    </div>
                </div>
            ) : null}

            {hasRecall ? (
                <div className="pulled-context-group">
                    <h4 className="pulled-context-group__label">Milestones</h4>
                    <div className="diag-snippet-list">
                        {recallHits.map((hit, idx) => (
                            <ExpandableSnippet
                                key={`recall-${hit.turn_number}-${idx}`}
                                title={hit.turn_number ? `Turn ${hit.turn_number}` : `Recall ${idx + 1}`}
                                text={hit.snippet || ''}
                            />
                        ))}
                    </div>
                </div>
            ) : null}

            {hasNce ? (
                <div className="pulled-context-group">
                    <h4 className="pulled-context-group__label">Lore</h4>
                    <div className="diag-snippet-list">
                        {nceSelected.map((hit) => (
                            <ExpandableSnippet
                                key={`${hit.entry_id}-${hit.chunk_id}`}
                                title={humanTitle(hit.title)}
                                text={hit.snippet || hit.title || ''}
                            />
                        ))}
                        {immediateLore && !nceSelected.length ? (
                            <ExpandableSnippet text={immediateLore} previewLen={120} />
                        ) : null}
                    </div>
                </div>
            ) : null}

            {hasScene ? (
                <div className="pulled-context-group">
                    <h4 className="pulled-context-group__label">People in the scene</h4>
                    <ul className="diag-char-list">
                        {activeCards.map((card) => {
                            const roster = resolveRosterChar(card.title, characters);
                            const canOpen = Boolean(onOpenStudioCharacter && (roster?.char_key || roster?.char_id));
                            const preview = showVitals ? vitalsPreview(card) : '';
                            return (
                                <li key={card.title} className="diag-char-row">
                                    {canOpen ? (
                                        <button
                                            type="button"
                                            className="diag-char-link"
                                            onClick={() => openChar(card)}
                                            title={`Open ${card.title} in Studio`}
                                        >
                                            <span className="diag-char-name">{card.title}</span>
                                            {preview ? <span className="diag-char-preview">{preview}</span> : null}
                                        </button>
                                    ) : (
                                        <div className="diag-char-static">
                                            <span className="diag-char-name">{card.title}</span>
                                            {preview ? <span className="diag-char-preview">{preview}</span> : null}
                                        </div>
                                    )}
                                </li>
                            );
                        })}
                    </ul>
                </div>
            ) : null}

            {hasTech ? (
                <div className="pulled-context-group">
                    <h4 className="pulled-context-group__label">Moves</h4>
                    <div className="diag-snippet-list">
                        {techHits.map((hit, idx) => (
                            <ExpandableSnippet
                                key={`${hit.id || hit.title}-${idx}`}
                                title={humanTitle(hit.title) || humanTitle(hit.id) || ''}
                                text={hit.snippet || hit.title || ''}
                            />
                        ))}
                    </div>
                </div>
            ) : null}

            {hasRef ? (
                <div className="pulled-context-group">
                    <h4 className="pulled-context-group__label">Mentioned</h4>
                    <div className="diag-snippet-list">
                        {refHits.map((hit, idx) => {
                            const line = String(hit.line || '').replace(/^\[[^\]]+\]\s*/, '').trim();
                            return (
                                <ExpandableSnippet
                                    key={`${hit.kind}-${hit.id}-${idx}`}
                                    title={hit.matched || hit.id || hit.kind || `Ref ${idx + 1}`}
                                    text={line}
                                />
                            );
                        })}
                        {!refHits.length && referencedCards.map((card) => (
                            <ExpandableSnippet
                                key={`${card.kind}-${card.title}`}
                                title={card.title}
                                text={card.body}
                            />
                        ))}
                    </div>
                </div>
            ) : null}

            {hasWorld ? (
                <div className="pulled-context-group">
                    <h4 className="pulled-context-group__label">World</h4>
                    <ExpandableSnippet title="World notes" text={worldContext} previewLen={120} />
                </div>
            ) : null}
        </section>
    );
}
