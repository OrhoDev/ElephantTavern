import React, { useState, useRef, useEffect, useMemo } from 'react';
import { buildSimplePrompt } from '../utils/simplePromptBuilder';
import { streamCloudAPI } from '../utils/apiClient';

/**
 * SimplePlayChat — The core chat view for Mobile Mode.
 * 
 * Receives an nceLite engine instance from SimpleModeApp so lore state
 * persists across tab switches. Runs scanAndActivate + applyDecay on
 * every submitted turn.
 */
export default function SimplePlayChat({ activeSession, settings, cards, onAddTurn, nceLite }) {
    const [input, setInput] = useState('');
    const [isGenerating, setIsGenerating] = useState(false);
    const [partialNarration, setPartialNarration] = useState('');
    const [statusToast, setStatusToast] = useState('');
    const [drawerOpen, setDrawerOpen] = useState(false);
    
    const messagesEndRef = useRef(null);
    const inputRef = useRef(null);

    const character = cards.find(c => c.id === activeSession?.target_character_id) || {};

    const scrollToBottom = () => {
        messagesEndRef.current?.scrollIntoView({ behavior: 'smooth' });
    };

    useEffect(() => {
        scrollToBottom();
    }, [activeSession?.turn_log, partialNarration]);

    useEffect(() => {
        inputRef.current?.focus();
    }, []);

    const activeLoreSnapshot = useMemo(() => {
        if (!nceLite) return [];
        return nceLite.getActiveLoreSnapshot();
    }, [nceLite, activeSession?.turn_log?.length]);

    const handleSend = async () => {
        if (!input.trim() || isGenerating) return;
        
        const userInput = input.trim();
        setInput('');
        setIsGenerating(true);
        setPartialNarration('');

        let nceTiers = { background: [], context: [], immediate: [] };
        if (nceLite) {
            setStatusToast('Scanning lore context...');
            const lastTurn = activeSession.turn_log[activeSession.turn_log.length - 1];
            const lastNarration = lastTurn?.panels
                ?.filter(p => p.kind === 'narration' || p.kind === 'dialogue')
                .map(p => p.content)
                .join(' ') || '';
            const scanBuffer = lastNarration + ' ' + userInput;
            nceLite.scanAndActivate(scanBuffer);
            nceLite.applyDecay();
            nceTiers = nceLite.getGravityTiers();
        }

        setStatusToast('Building prompt...');
        const messages = buildSimplePrompt({
            characterCard: character,
            userPersona: activeSession.user_character,
            worldState: null,
            nceTiers,
            chatHistory: activeSession.turn_log,
            latestUserInput: userInput
        });

        const provider = settings.provider || 'openrouter';
        const apiKey = settings.apiKeys?.[provider] || '';
        const model = settings.model || 'meta-llama/llama-3-8b-instruct:free';

        if (!apiKey) {
            setStatusToast('');
            setIsGenerating(false);
            alert(`API Key for "${provider}" is missing. Configure it in Settings.`);
            return;
        }

        let fullResponse = '';
        setStatusToast(`${model} generating...`);

        try {
            await streamCloudAPI({
                provider,
                apiKey,
                model,
                messages,
                onToken: (token) => {
                    fullResponse += token;
                    setPartialNarration(fullResponse);
                },
                onError: (err) => {
                    console.error('API Error:', err);
                    setStatusToast('');
                    alert('API Error: ' + err.message);
                }
            });

            const nceSnapshot = nceLite ? nceLite.getActiveLoreSnapshot() : [];
            await onAddTurn({
                user_input: userInput,
                panels: [{ kind: 'narration', content: fullResponse }],
                nce_active: nceSnapshot
            });
            
        } catch (error) {
            console.error('Generation Failed:', error);
            alert('Generation Failed: ' + error.message);
        } finally {
            setIsGenerating(false);
            setPartialNarration('');
            setStatusToast('');
        }
    };

    return (
        <div className="sm-play">
            {/* Status Toast */}
            {statusToast && (
                <div className="sm-toast">{statusToast}</div>
            )}

            {/* Header */}
            <div className="sm-play__header">
                <div className="sm-play__char-name">{character.name || 'Unknown Character'}</div>
                <button 
                    onClick={() => setDrawerOpen(!drawerOpen)} 
                    className="sm-play__state-btn"
                    aria-label="Toggle state drawer"
                >
                    <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                        <circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.65 1.65 0 00.33 1.82l.06.06a2 2 0 010 2.83 2 2 0 01-2.83 0l-.06-.06a1.65 1.65 0 00-1.82-.33 1.65 1.65 0 00-1 1.51V21a2 2 0 01-4 0v-.09A1.65 1.65 0 009 19.4a1.65 1.65 0 00-1.82.33l-.06.06a2 2 0 01-2.83-2.83l.06-.06A1.65 1.65 0 004.68 15a1.65 1.65 0 00-1.51-1H3a2 2 0 010-4h.09A1.65 1.65 0 004.6 9a1.65 1.65 0 00-.33-1.82l-.06-.06a2 2 0 012.83-2.83l.06.06A1.65 1.65 0 009 4.68a1.65 1.65 0 001-1.51V3a2 2 0 014 0v.09a1.65 1.65 0 001 1.51 1.65 1.65 0 001.82-.33l.06-.06a2 2 0 012.83 2.83l-.06.06A1.65 1.65 0 0019.4 9a1.65 1.65 0 001.51 1H21a2 2 0 010 4h-.09a1.65 1.65 0 00-1.51 1z"/>
                    </svg>
                </button>
            </div>

            {/* Chat Area */}
            <div className="sm-play__messages">
                {/* First message / greeting */}
                {activeSession?.turn_log.length === 0 && character.first_mes && (
                    <div className="sm-msg sm-msg--ai">
                        <div className="sm-msg__speaker">{character.name}</div>
                        <div className="sm-msg__body">{character.first_mes}</div>
                    </div>
                )}

                {activeSession?.turn_log.map((turn, i) => (
                    <div key={i} className="sm-turn">
                        {turn.user_input && (
                            <div className="sm-msg sm-msg--user">
                                <div className="sm-msg__body">{turn.user_input}</div>
                            </div>
                        )}
                        {turn.panels.filter(p => p.kind === 'narration' || p.kind === 'dialogue').map((p, j) => (
                            <div key={j} className="sm-msg sm-msg--ai">
                                <div className="sm-msg__speaker">{character.name}</div>
                                <div className="sm-msg__body">{p.content}</div>
                            </div>
                        ))}
                    </div>
                ))}
                
                {/* Streaming partial */}
                {isGenerating && (
                    <div className="sm-turn">
                        <div className="sm-msg sm-msg--ai">
                            <div className="sm-msg__speaker">{character.name}</div>
                            <div className="sm-msg__body">
                                {partialNarration || <span className="sm-pulse">...</span>}
                            </div>
                        </div>
                    </div>
                )}
                <div ref={messagesEndRef} />
            </div>

            {/* Input Area */}
            <div className="sm-play__input-zone">
                <form className="sm-play__input-form" onSubmit={e => { e.preventDefault(); handleSend(); }}>
                    <textarea 
                        ref={inputRef}
                        className="sm-play__textarea"
                        onFocus={(e) => {
                            try {
                                e.target.scrollIntoView({ block: 'nearest', inline: 'nearest' });
                            } catch {
                                /* ignore */
                            }
                        }}
                        rows="2"
                        placeholder="Type your action..."
                        value={input}
                        onChange={e => setInput(e.target.value)}
                        onKeyDown={e => {
                            if (e.key === 'Enter' && !e.shiftKey) {
                                e.preventDefault();
                                handleSend();
                            }
                        }}
                    />
                    <button 
                        type="submit"
                        disabled={isGenerating || !input.trim()}
                        className="sm-play__send-btn"
                        aria-label="Send"
                    >
                        <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
                            <path d="M22 2L11 13M22 2l-7 20-4-9-9-4 20-7z" strokeLinecap="round" strokeLinejoin="round" />
                        </svg>
                    </button>
                </form>
            </div>

            {/* State Drawer (right edge swipe) */}
            <div className={`sm-drawer ${drawerOpen ? 'sm-drawer--open' : ''}`}>
                <div className="sm-drawer__header">
                    <h3>Active State</h3>
                    <button onClick={() => setDrawerOpen(false)} className="sm-drawer__close" aria-label="Close drawer">&times;</button>
                </div>
                <div className="sm-drawer__section">
                    <p className="sm-drawer__note">
                        Full RPG diagnostics and Analyst vitals are available in Full Mode only.
                    </p>
                </div>
                <div className="sm-drawer__section">
                    <h4>NCE-Lite Active Lore</h4>
                    {activeLoreSnapshot.length > 0 ? (
                        <ul className="sm-drawer__lore-list">
                            {activeLoreSnapshot.map((item, i) => (
                                <li key={item.id || i} className="sm-drawer__lore-item">
                                    <span className="sm-drawer__lore-label">{item.id}</span>
                                    <span className="sm-drawer__lore-sal">{(item.salience * 100).toFixed(0)}%</span>
                                </li>
                            ))}
                        </ul>
                    ) : (
                        <p className="sm-drawer__empty">No lore chunks active.</p>
                    )}
                </div>
            </div>
            {drawerOpen && <div className="sm-drawer-overlay" onClick={() => setDrawerOpen(false)} />}
        </div>
    );
}
