import { useEffect, useRef, useState } from 'react';
import GhostButton from '../../components/ui/GhostButton';
import PrimaryButton from '../../components/ui/PrimaryButton';
import useBackdropClose from '../../hooks/useBackdropClose';
import StudioFileButton from './StudioFileButton';
import { MUSIC_MOOD_TAGS } from '../../constants/musicMoodTags';

const MOOD_LABELS = {
    combat: 'Combat',
    social: 'Social',
    downtime: 'Downtime',
};

function initialMoodTags(existingTags) {
    return MUSIC_MOOD_TAGS.filter((t) =>
        (existingTags || []).some((raw) => String(raw || '').trim().toLowerCase() === t),
    );
}

export default function TrackModal({ apiBase, existing, onClose, onCreated }) {
    const base = apiBase.replace(/\/$/, '');
    const isEdit = Boolean(existing?.id);
    const [name, setName] = useState(existing?.name || '');
    const [moodTags, setMoodTags] = useState(() => initialMoodTags(existing?.tags));
    const [file, setFile] = useState(null);
    const [busy, setBusy] = useState(false);
    const [error, setError] = useState('');
    const [previewUrl, setPreviewUrl] = useState(null);
    const audioRef = useRef(null);
    const [isPlaying, setIsPlaying] = useState(false);
    const { ref: overlayRef, onMouseDown: onOverlayMouseDown, onClick: onOverlayClick } =
        useBackdropClose(onClose);
    const onCloseRef = useRef(onClose);
    onCloseRef.current = onClose;

    useEffect(() => {
        const onKey = (e) => { if (e.key === 'Escape') onCloseRef.current?.(); };
        document.addEventListener('keydown', onKey);
        return () => document.removeEventListener('keydown', onKey);
    }, []);

    useEffect(() => () => {
        audioRef.current?.pause();
        if (previewUrl) URL.revokeObjectURL(previewUrl);
    }, [previewUrl]);

    const onPickFile = (f) => {
        if (!f) return;
        setFile(f);
        if (previewUrl) URL.revokeObjectURL(previewUrl);
        setPreviewUrl(URL.createObjectURL(f));
        if (!name.trim()) {
            const stem = f.name.replace(/\.[^.]+$/, '').replace(/[_-]+/g, ' ');
            setName(stem.charAt(0).toUpperCase() + stem.slice(1));
        }
    };

    const toggleMoodTag = (tag) => {
        setMoodTags((prev) => (prev.includes(tag) ? prev.filter((t) => t !== tag) : [...prev, tag]));
    };

    const togglePreview = () => {
        if (isPlaying) {
            audioRef.current?.pause();
            setIsPlaying(false);
            return;
        }
        if (!previewUrl) return;
        const audio = new Audio(previewUrl);
        audio.onended = () => setIsPlaying(false);
        audio.play().catch(() => {});
        audioRef.current = audio;
        setIsPlaying(true);
    };

    const submit = async () => {
        if (!name.trim()) return;
        setBusy(true);
        setError('');
        try {
            if (isEdit) {
                const r = await fetch(`${base}/api/library/tracks/${encodeURIComponent(existing.id)}`, {
                    method: 'PATCH',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ name, tags: moodTags }),
                });
                if (!r.ok) { setError(await r.text()); setBusy(false); return; }
                const updated = await r.json();
                onCreated?.(updated);
                onClose?.();
            } else {
                if (!file) { setError('Audio file required'); setBusy(false); return; }
                const fd = new FormData();
                fd.append('name', name.trim());
                fd.append('tags', moodTags.join(', '));
                fd.append('file', file);
                const r = await fetch(`${base}/api/library/tracks`, { method: 'POST', body: fd });
                if (!r.ok) { setError(await r.text()); setBusy(false); return; }
                const created = await r.json();
                onCreated?.(created);
                onClose?.();
            }
        } catch (e) { setError(String(e)); }
        setBusy(false);
    };

    return (
        <div
            ref={overlayRef}
            className="et-modal-overlay"
            onMouseDown={onOverlayMouseDown}
            onClick={onOverlayClick}
        >
            <div className="et-modal et-modal--wide">
                <div className="et-modal-content">
                    <h3 className="et-modal-title">{isEdit ? 'Edit track' : 'New track'}</h3>
                    {error && <div className="et-studio-banner et-studio-banner--err">{error}</div>}
                    <label className="et-modal-field">
                        <span className="et-studio-field__l">Name</span>
                        <input
                            type="text"
                            className="et-studio-input"
                            value={name}
                            onChange={(e) => setName(e.target.value)}
                            autoFocus
                        />
                    </label>
                    {!isEdit && (
                        <div className="et-modal-field">
                            <span className="et-studio-field__l">Audio</span>
                            <StudioFileButton
                                accept=".mp3,.ogg,.wav,.flac,audio/*"
                                label="Upload audio"
                                fileName={file?.name || ''}
                                onPick={onPickFile}
                            />
                        </div>
                    )}
                    {previewUrl && (
                        <div className="et-modal-field">
                            <GhostButton
                                type="button"
                                className={`et-audio-preview ${isPlaying ? 'et-audio-preview--playing' : ''}`}
                                onClick={togglePreview}
                            >
                                {isPlaying ? '⏹' : '▶'} Preview
                            </GhostButton>
                        </div>
                    )}
                    <div className="et-modal-field">
                        <span className="et-studio-field__l">Mood tags</span>
                        <div className="et-studio-toggles">
                            {MUSIC_MOOD_TAGS.map((tag) => (
                                <label key={tag} className="et-studio-check">
                                    <input
                                        type="checkbox"
                                        checked={moodTags.includes(tag)}
                                        onChange={() => toggleMoodTag(tag)}
                                    />
                                    {MOOD_LABELS[tag] || tag}
                                </label>
                            ))}
                        </div>
                    </div>
                </div>
                <div className="et-modal-footer">
                    <GhostButton type="button" className="et-studio-btn" onClick={onClose}>
                        Cancel
                    </GhostButton>
                    <PrimaryButton
                        type="button"
                        className="et-studio-btn et-studio-btn--primary"
                        disabled={!name.trim() || busy || (!isEdit && !file)}
                        onClick={submit}
                    >
                        {busy ? 'Saving…' : isEdit ? 'Save changes' : 'Create track'}
                    </PrimaryButton>
                </div>
            </div>
        </div>
    );
}
