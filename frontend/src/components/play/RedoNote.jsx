import { useState } from 'react';
import GhostButton from '../ui/GhostButton';

/** One line saying what the next take should do differently. It is used once and not saved. */
export default function RedoNote({ onRedo, onCancel }) {
    const [note, setNote] = useState('');
    const ready = note.trim() !== '';

    return (
        <form
            className="et-redo-note"
            onSubmit={(e) => { e.preventDefault(); if (ready) onRedo(note.trim()); }}
            onKeyDown={(e) => { if (e.key === 'Escape') onCancel(); }}
        >
            <input
                type="text"
                className="et-redo-note__input"
                value={note}
                maxLength={600}
                autoFocus
                onChange={(e) => setNote(e.target.value)}
                placeholder="What should change? Colder, shorter, she refuses…"
                aria-label="What should change in this reply"
            />
            <GhostButton type="submit" className="et-draft-btn" disabled={!ready}>Redo</GhostButton>
            <GhostButton type="button" className="et-draft-btn" onClick={onCancel}>Cancel</GhostButton>
        </form>
    );
}
