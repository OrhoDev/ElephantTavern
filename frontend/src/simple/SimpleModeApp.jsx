import React, { useState, useRef, useMemo } from 'react';
import { useSimpleChatState } from './hooks/useSimpleChatState';
import { NCELiteEngine } from './utils/nceLite';
import { useVisualViewportInsets } from '../hooks/useVisualViewportInsets';
import SimplePlayChat from './components/SimplePlayChat';
import SimpleShelf from './components/SimpleShelf';
import SimpleSettings from './components/SimpleSettings';
import SimpleMiniStudio from './components/SimpleMiniStudio';
import './simple-mode.css';

/**
 * SimpleModeApp — Root container for the serverless Mobile Mode experience.
 *
 * Owns the NCE-Lite engine instance so lore state persists across tab switches.
 * Uses a bottom navigation bar with inline SVG icons (no emojis).
 */
export default function SimpleModeApp({ onExitSimpleMode }) {
    useVisualViewportInsets();
    const {
        cards,
        sessions,
        activeSession,
        settings,
        loading,
        importCard,
        startSession,
        loadSession,
        addTurnToSession,
        saveSettings,
        clearSessions
    } = useSimpleChatState();

    const [activeTab, setActiveTab] = useState('shelf');

    // Single NCE-Lite instance that lives for the app lifetime
    const nceLiteRef = useRef(null);
    if (!nceLiteRef.current) {
        nceLiteRef.current = new NCELiteEngine();
    }

    if (loading) {
        return (
            <div className="sm-loading">
                <div className="sm-loading__spinner" />
                <div className="sm-loading__text">Loading Mobile Mode...</div>
            </div>
        );
    }

    const renderTab = () => {
        switch (activeTab) {
            case 'play':
                if (!activeSession) {
                    return (
                        <div className="sm-empty-state">
                            <svg width="48" height="48" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" className="sm-empty-state__icon">
                                <path d="M21 15a2 2 0 01-2 2H7l-4 4V5a2 2 0 012-2h14a2 2 0 012 2z"/>
                            </svg>
                            <h2 className="sm-empty-state__title">No Active Session</h2>
                            <p className="sm-empty-state__desc">Import a character from the Shelf to begin.</p>
                            <button 
                                onClick={() => setActiveTab('shelf')}
                                className="sm-btn sm-btn--primary"
                            >
                                Open Shelf
                            </button>
                        </div>
                    );
                }
                return (
                    <SimplePlayChat 
                        activeSession={activeSession} 
                        settings={settings}
                        cards={cards}
                        onAddTurn={addTurnToSession}
                        nceLite={nceLiteRef.current}
                    />
                );
            case 'shelf':
                return (
                    <SimpleShelf 
                        cards={cards}
                        sessions={sessions}
                        onImportCard={importCard}
                        onStartSession={async (cardId) => {
                            await startSession(cardId, 'User');
                            setActiveTab('play');
                        }}
                        onLoadSession={async (sessionId) => {
                            await loadSession(sessionId);
                            setActiveTab('play');
                        }}
                        onClearSessions={clearSessions}
                    />
                );
            case 'studio':
                return (
                    <SimpleMiniStudio 
                        activeSession={activeSession}
                        cards={cards}
                        onUpdateCard={importCard}
                    />
                );
            case 'settings':
                return (
                    <SimpleSettings 
                        settings={settings}
                        onSaveSettings={saveSettings}
                        onToggleMode={onExitSimpleMode}
                    />
                );
            default:
                return null;
        }
    };

    return (
        <div className="sm-shell">
            {/* Main Content Area */}
            <div className="sm-shell__content">
                {renderTab()}
            </div>

            {/* Bottom Navigation Bar */}
            <nav className="sm-nav" aria-label="Mobile Mode navigation">
                <button 
                    onClick={() => setActiveTab('play')}
                    className={`sm-nav__btn ${activeTab === 'play' ? 'sm-nav__btn--active' : ''}`}
                    aria-current={activeTab === 'play' ? 'page' : undefined}
                >
                    <svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                        <path d="M21 15a2 2 0 01-2 2H7l-4 4V5a2 2 0 012-2h14a2 2 0 012 2z"/>
                    </svg>
                    <span className="sm-nav__label">Play</span>
                </button>
                <button 
                    onClick={() => setActiveTab('shelf')}
                    className={`sm-nav__btn ${activeTab === 'shelf' ? 'sm-nav__btn--active' : ''}`}
                    aria-current={activeTab === 'shelf' ? 'page' : undefined}
                >
                    <svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                        <path d="M4 19.5A2.5 2.5 0 016.5 17H20"/><path d="M6.5 2H20v20H6.5A2.5 2.5 0 014 19.5v-15A2.5 2.5 0 016.5 2z"/>
                    </svg>
                    <span className="sm-nav__label">Shelf</span>
                </button>
                <button 
                    onClick={() => setActiveTab('studio')}
                    className={`sm-nav__btn ${activeTab === 'studio' ? 'sm-nav__btn--active' : ''}`}
                    aria-current={activeTab === 'studio' ? 'page' : undefined}
                >
                    <svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                        <path d="M11 4H4a2 2 0 00-2 2v14a2 2 0 002 2h14a2 2 0 002-2v-7"/><path d="M18.5 2.5a2.121 2.121 0 013 3L12 15l-4 1 1-4 9.5-9.5z"/>
                    </svg>
                    <span className="sm-nav__label">Studio</span>
                </button>
                <button 
                    onClick={() => setActiveTab('settings')}
                    className={`sm-nav__btn ${activeTab === 'settings' ? 'sm-nav__btn--active' : ''}`}
                    aria-current={activeTab === 'settings' ? 'page' : undefined}
                >
                    <svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                        <circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.65 1.65 0 00.33 1.82l.06.06a2 2 0 010 2.83 2 2 0 01-2.83 0l-.06-.06a1.65 1.65 0 00-1.82-.33 1.65 1.65 0 00-1 1.51V21a2 2 0 01-4 0v-.09A1.65 1.65 0 009 19.4a1.65 1.65 0 00-1.82.33l-.06.06a2 2 0 01-2.83-2.83l.06-.06A1.65 1.65 0 004.68 15a1.65 1.65 0 00-1.51-1H3a2 2 0 010-4h.09A1.65 1.65 0 004.6 9a1.65 1.65 0 00-.33-1.82l-.06-.06a2 2 0 012.83-2.83l.06.06A1.65 1.65 0 009 4.68a1.65 1.65 0 001-1.51V3a2 2 0 014 0v.09a1.65 1.65 0 001 1.51 1.65 1.65 0 001.82-.33l.06-.06a2 2 0 012.83 2.83l-.06.06A1.65 1.65 0 0019.4 9a1.65 1.65 0 001.51 1H21a2 2 0 010 4h-.09a1.65 1.65 0 00-1.51 1z"/>
                    </svg>
                    <span className="sm-nav__label">Settings</span>
                </button>
            </nav>
        </div>
    );
}
