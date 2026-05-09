import { useState, useMemo, useEffect, useCallback } from 'react';
import { buildMemoryFacts } from '../../utils/memoryFacts';

/**
 * Right drawer: chat-first — story search + grounded context facts only.
 * Events, techniques, export, and raw diagnostics live in Advanced.
 */
export default function HistoryPanel({
    isOpen,
    turnLog,
    eventLog,
    worldState = '',
    characters = [],
    turns: _turns = [],
    sessionId = null,
    onMemoryHoverEngineTurn,
    /** When true, panel fills a parent drawer (no fixed overlay). */
    embedInDrawer = false,
    /** Story-only: hide context facts tab (History drawer transcript). */
    dialogueOnly = false,
}) {
    const [query, setQuery] = useState('');
    const [activeTab, setActiveTab] = useState('dialogue');
    const [pinnedFactIds, setPinnedFactIds] = useState(() => new Set());
    const [dismissedFactIds, setDismissedFactIds] = useState(() => new Set());

    useEffect(() => {
        const sid = sessionId || 'anon';
        try {
            const p = localStorage.getItem(`et-ctx-pin-${sid}`);
            const d = localStorage.getItem(`et-ctx-dis-${sid}`);
            setPinnedFactIds(p ? new Set(JSON.parse(p)) : new Set());
            setDismissedFactIds(d ? new Set(JSON.parse(d)) : new Set());
        } catch {
            setPinnedFactIds(new Set());
            setDismissedFactIds(new Set());
        }
    }, [sessionId]);

    const persistPins = useCallback(
        (next) => {
            setPinnedFactIds(next);
            try {
                localStorage.setItem(`et-ctx-pin-${sessionId || 'anon'}`, JSON.stringify([...next]));
            } catch {
                /* ignore */
            }
        },
        [sessionId],
    );

    const persistDismiss = useCallback(
        (next) => {
            setDismissedFactIds(next);
            try {
                localStorage.setItem(`et-ctx-dis-${sessionId || 'anon'}`, JSON.stringify([...next]));
            } catch {
                /* ignore */
            }
        },
        [sessionId],
    );

    const memoryFacts = useMemo(
        () => buildMemoryFacts({ worldState, eventLog, characters }),
        [worldState, eventLog, characters],
    );

    const visibleFacts = useMemo(() => {
        const filtered = memoryFacts.filter((f) => !dismissedFactIds.has(f.id));
        return [...filtered].sort((a, b) => {
            const ap = pinnedFactIds.has(a.id) ? 1 : 0;
            const bp = pinnedFactIds.has(b.id) ? 1 : 0;
            return bp - ap;
        });
    }, [memoryFacts, dismissedFactIds, pinnedFactIds]);

    const dialogueResults = useMemo(() => {
        if (!turnLog?.length) return [];
        if (!query.trim()) return turnLog;

        const lower = query.toLowerCase();
        return turnLog.filter((entry) => {
            if (entry.user_input?.toLowerCase().includes(lower)) return true;
            if (entry.scene?.toLowerCase().includes(lower)) return true;
            if (
                entry.panels?.some((p) => {
                    if (p.text?.toLowerCase().includes(lower)) return true;
                    if (p.speaker?.toLowerCase().includes(lower)) return true;
                    return false;
                })
            )
                return true;
            return false;
        });
    }, [query, turnLog]);

    const highlightMatch = (text, q) => {
        if (!q || !text) return text;
        const lower = q.toLowerCase();
        const idx = text.toLowerCase().indexOf(lower);
        if (idx === -1) return text;
        return (
            <>
                {text.substring(0, idx)}
                <mark style={{ background: '#ff0', color: '#000', padding: '0 1px' }}>{text.substring(idx, idx + q.length)}</mark>
                {text.substring(idx + q.length)}
            </>
        );
    };

    const getSnippet = (entry) => {
        const lower = query.toLowerCase();
        if (entry.user_input?.toLowerCase().includes(lower)) {
            return { type: 'action', text: entry.user_input };
        }
        for (const p of entry.panels || []) {
            if (p.text?.toLowerCase().includes(lower)) {
                return {
                    type: p.type,
                    speaker: p.speaker,
                    text: p.text.substring(0, 120) + (p.text.length > 120 ? '...' : ''),
                };
            }
            if (p.speaker?.toLowerCase().includes(lower)) {
                return { type: p.type, speaker: p.speaker, text: p.text?.substring(0, 80) || '' };
            }
        }
        const narr = entry.panels?.find((p) => p.type === 'narration' || p.type === 'dialogue');
        return narr
            ? { type: narr.type, speaker: narr.speaker, text: narr.text?.substring(0, 100) || '' }
            : { type: 'action', text: entry.user_input || '' };
    };

    const effectiveTab = dialogueOnly ? 'dialogue' : activeTab;

    return (
        <div
            className={`right-panel right-panel--play ${embedInDrawer ? 'drawer-history-embed open' : ''} ${!embedInDrawer && isOpen ? 'open' : ''}`}
        >
            <div className="rp-inner">
                <div className="rp-header">
                    <span className="rp-title">{dialogueOnly ? 'History' : 'Story & memory'}</span>
                    <span className="rp-sub">
                        {dialogueOnly
                            ? 'Search this timeline’s turns'
                            : 'Search the thread · peek what the world remembers'}
                    </span>
                </div>

                {!dialogueOnly && (
                    <div className="hp-tabs hp-tabs--two">
                        <button
                            type="button"
                            className={`hp-tab ${activeTab === 'dialogue' ? 'active' : ''}`}
                            onClick={() => setActiveTab('dialogue')}
                        >
                            Story
                        </button>
                        <button
                            type="button"
                            className={`hp-tab ${activeTab === 'context' ? 'active' : ''}`}
                            onClick={() => setActiveTab('context')}
                        >
                            Context
                        </button>
                    </div>
                )}

                <div className="hp-search-wrap">
                    <input
                        className="hp-search"
                        value={query}
                        onChange={(e) => setQuery(e.target.value)}
                        placeholder={
                            effectiveTab === 'dialogue' ? 'Search your story…' : 'Filter context lines…'
                        }
                    />
                </div>

                <div className="hp-results">
                    {effectiveTab === 'context' && (
                        <>
                            <div className="ctx-rail-hint ctx-rail-hint--soft">
                                Hover a fact with a turn number to jump there in the main view. Pin or dismiss is
                                saved per session (UI).
                            </div>
                            {visibleFacts.length === 0 && (
                                <div className="hp-empty">Nothing here yet — keep playing.</div>
                            )}
                            {visibleFacts
                                .filter((f) => !query.trim() || f.label.toLowerCase().includes(query.toLowerCase()))
                                .map((f) => (
                                    <div
                                        key={f.id}
                                        className={`ctx-fact ${pinnedFactIds.has(f.id) ? 'ctx-fact--pinned' : ''}`}
                                        onMouseEnter={() => {
                                            if (f.engineTurn != null && onMemoryHoverEngineTurn)
                                                onMemoryHoverEngineTurn(f.engineTurn);
                                        }}
                                    >
                                        <span className="ctx-fact-tag">[{f.tag}]</span>
                                        <span className="ctx-fact-label">{f.label}</span>
                                        <div className="ctx-fact-actions">
                                            <button
                                                type="button"
                                                className="ctx-fact-pin"
                                                title={pinnedFactIds.has(f.id) ? 'Unpin' : 'Pin'}
                                                onClick={() => {
                                                    const n = new Set(pinnedFactIds);
                                                    if (n.has(f.id)) n.delete(f.id);
                                                    else n.add(f.id);
                                                    persistPins(n);
                                                }}
                                            >
                                                {pinnedFactIds.has(f.id) ? '🔒' : '⭘'}
                                            </button>
                                            <button
                                                type="button"
                                                className="ctx-fact-x"
                                                title="Hide"
                                                onClick={() => {
                                                    const n = new Set(dismissedFactIds);
                                                    n.add(f.id);
                                                    persistDismiss(n);
                                                }}
                                            >
                                                ×
                                            </button>
                                        </div>
                                    </div>
                                ))}
                        </>
                    )}

                    {effectiveTab === 'dialogue' && (
                        <>
                            {dialogueResults.length === 0 && (
                                <div className="hp-empty">{query ? 'No matches.' : 'Your turns will show up here.'}</div>
                            )}
                            {dialogueResults.map((entry, i) => {
                                const snippet = getSnippet(entry);
                                return (
                                    <div key={i} className="hp-result">
                                        <div className="hp-result-header">
                                            <span className="hp-turn-num">T{entry.turn}</span>
                                            <span className="hp-scene">{entry.scene}</span>
                                        </div>
                                        <div className="hp-action">
                                            <span className="hp-action-label">→</span>
                                            <span>{highlightMatch(entry.user_input, query)}</span>
                                        </div>
                                        {snippet.speaker && (
                                            <div className="hp-snippet">
                                                <span className="hp-snippet-speaker">{highlightMatch(snippet.speaker, query)}:</span>
                                                <span className="hp-snippet-text"> "{highlightMatch(snippet.text, query)}"</span>
                                            </div>
                                        )}
                                        {!snippet.speaker && snippet.type !== 'action' && (
                                            <div className="hp-snippet">
                                                <span className="hp-snippet-text">{highlightMatch(snippet.text, query)}</span>
                                            </div>
                                        )}
                                    </div>
                                );
                            })}
                        </>
                    )}
                </div>
            </div>
        </div>
    );
}
