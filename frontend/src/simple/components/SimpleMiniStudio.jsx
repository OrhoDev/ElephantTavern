import React, { useState, useEffect } from 'react';

export default function SimpleMiniStudio({ activeSession, cards, onUpdateCard }) {
    const character = cards.find(c => c.id === activeSession?.target_character_id);

    const [desc, setDesc] = useState('');
    const [persona, setPersona] = useState('');
    const [system, setSystem] = useState('');

    useEffect(() => {
        if (character) {
            setDesc(character.description || '');
            setPersona(character.personality || '');
            setSystem(character.system_prompt || '');
        }
    }, [character]);

    if (!character) {
        return (
            <div className="sm-empty-state">
                <svg width="48" height="48" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" className="sm-empty-state__icon">
                    <path d="M11 4H4a2 2 0 00-2 2v14a2 2 0 002 2h14a2 2 0 002-2v-7"/><path d="M18.5 2.5a2.121 2.121 0 013 3L12 15l-4 1 1-4 9.5-9.5z"/>
                </svg>
                <h2 className="sm-empty-state__title">No Character Selected</h2>
                <p className="sm-empty-state__desc">Start a chat session from the Shelf to edit a character here.</p>
            </div>
        );
    }

    const handleSave = () => {
        onUpdateCard({
            ...character,
            description: desc,
            personality: persona,
            system_prompt: system
        });
    };

    return (
        <div className="sm-studio">
            <h2 className="sm-studio__title">Mini-Studio</h2>
            <p className="sm-studio__subtitle">
                Editing <strong>{character.name}</strong>
            </p>

            <div className="sm-field">
                <label className="sm-studio__field-label">Description (Appearance and Background)</label>
                <textarea 
                    className="sm-field__textarea"
                    value={desc}
                    onChange={(e) => setDesc(e.target.value)}
                />
            </div>

            <div className="sm-field">
                <label className="sm-studio__field-label">Personality and Speech Style</label>
                <textarea 
                    className="sm-field__textarea"
                    value={persona}
                    onChange={(e) => setPersona(e.target.value)}
                />
            </div>

            <div className="sm-field">
                <label className="sm-studio__field-label">System Prompt</label>
                <textarea 
                    className="sm-field__textarea"
                    value={system}
                    onChange={(e) => setSystem(e.target.value)}
                    style={{ minHeight: '80px' }}
                />
            </div>

            <div className="sm-studio__advanced-badge">
                <span>Advanced RPG Mechanics</span>
                <span className="sm-studio__badge-tag">Full Mode Only</span>
            </div>

            <button 
                onClick={handleSave}
                className="sm-btn sm-btn--primary sm-btn--full"
                style={{ marginTop: '1rem' }}
            >
                Save Changes
            </button>
        </div>
    );
}
