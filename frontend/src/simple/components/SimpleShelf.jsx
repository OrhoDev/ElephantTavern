import React, { useRef, useState } from 'react';
import { extractCharaFromPNG } from '../utils/pngParser';

export default function SimpleShelf({ cards, sessions, onImportCard, onStartSession, onLoadSession, onClearSessions }) {
    const fileInputRef = useRef(null);
    const [importing, setImporting] = useState(false);
    const [errorMsg, setErrorMsg] = useState('');

    const handleImportFile = async (e) => {
        const file = e.target.files[0];
        if (!file) return;

        setImporting(true);
        setErrorMsg('');
        
        try {
            let cardData = null;
            if (file.type === 'application/json' || file.name.endsWith('.json')) {
                const text = await file.text();
                cardData = JSON.parse(text);
            } else if (file.type === 'image/png' || file.name.endsWith('.png')) {
                cardData = await extractCharaFromPNG(file);
            } else {
                throw new Error('Unsupported file format. Please upload a .png or .json Character Card.');
            }
            
            // Normalize card format (Tavern V2 wraps data inside a `data` key)
            const normalizedData = cardData.data || cardData;
            
            await onImportCard(normalizedData);
            
            if (fileInputRef.current) {
                fileInputRef.current.value = '';
            }
        } catch (err) {
            console.error('Import error:', err);
            setErrorMsg(err.message);
        } finally {
            setImporting(false);
        }
    };

    return (
        <div className="sm-shelf">
            <h2 className="sm-shelf__title">The Shelf</h2>

            {/* Import Zone */}
            <div className="sm-shelf__import-zone">
                <div className="sm-shelf__import-label">Import Character</div>
                <input 
                    type="file" 
                    accept=".json,.png" 
                    className="hidden" 
                    style={{ display: 'none' }}
                    ref={fileInputRef} 
                    onChange={handleImportFile}
                />
                <button 
                    onClick={() => fileInputRef.current?.click()}
                    disabled={importing}
                    className="sm-btn sm-btn--primary sm-btn--full"
                >
                    {importing ? 'Importing...' : 'Upload .PNG or .JSON Card'}
                </button>
                {errorMsg && <div className="sm-shelf__error">{errorMsg}</div>}
            </div>

            {/* Character Cards */}
            <div className="sm-shelf__section-title">Available Characters</div>
            <div className="sm-shelf__grid">
                {cards.map(card => (
                    <div key={card.id} className="sm-card-tile">
                        <div>
                            <div className="sm-card-tile__name">{card.name || 'Unnamed'}</div>
                            <div className="sm-card-tile__desc">
                                {card.description || 'No description available.'}
                            </div>
                        </div>
                        <button 
                            onClick={() => onStartSession(card.id)}
                            className="sm-btn sm-btn--ghost sm-btn--full"
                            style={{ marginTop: '0.75rem' }}
                        >
                            Start Chat
                        </button>
                    </div>
                ))}
            </div>
            {cards.length === 0 && (
                <div className="sm-shelf__empty">No characters imported yet.</div>
            )}

            {/* Sessions */}
            <div className="sm-shelf__section-header">
                <div className="sm-shelf__section-title">Recent Sessions</div>
                {sessions.length > 0 && (
                    <button 
                        onClick={() => {
                            if (window.confirm('Delete all Mobile Mode sessions?')) {
                                onClearSessions();
                            }
                        }}
                        className="sm-btn sm-btn--danger"
                    >
                        Clear All
                    </button>
                )}
            </div>
            
            <div className="sm-shelf__sessions-list">
                {sessions.map(session => (
                    <div key={session.session_id} className="sm-session-row">
                        <div>
                            <div className="sm-session-row__target">
                                {session.target_character_id}
                            </div>
                            <div className="sm-session-row__meta">
                                {session.turn_log.length} turn{session.turn_log.length !== 1 ? 's' : ''}
                            </div>
                        </div>
                        <button 
                            onClick={() => onLoadSession(session.session_id)}
                            className="sm-btn sm-btn--primary"
                        >
                            Resume
                        </button>
                    </div>
                ))}
                {sessions.length === 0 && (
                    <div className="sm-shelf__empty">No active sessions.</div>
                )}
            </div>
        </div>
    );
}
