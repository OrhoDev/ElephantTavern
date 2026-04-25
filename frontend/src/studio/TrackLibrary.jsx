import { useCallback, useEffect, useRef, useState } from 'react';
import GhostButton from '../components/ui/GhostButton';
import { Icons } from '../components/ui/Icons';

export default function TrackLibrary({ apiBase, onOpenModal, onRefreshToken }) {
    const base = apiBase.replace(/\/$/, '');
    const [tracks, setTracks] = useState([]);
    const [deleteConfirm, setDeleteConfirm] = useState(null);
    const [playing, setPlaying] = useState(null);
    const audioRef = useRef(null);

    const load = useCallback(async () => {
        try {
            const r = await fetch(`${base}/api/library/tracks`);
            if (r.ok) setTracks(await r.json());
        } catch { /* */ }
    }, [base]);

    useEffect(() => { load(); }, [load, onRefreshToken]);

    const togglePlay = (track) => {
        if (playing === track.id) {
            audioRef.current?.pause();
            audioRef.current = null;
            setPlaying(null);
            return;
        }
        audioRef.current?.pause();
        const url = `${base.replace(/:\d+$/, ':8080')}/library/tracks/${encodeURIComponent(track.file)}`;
        const audio = new Audio(url);
        audio.onended = () => setPlaying(null);
        audio.play().catch(() => {});
        audioRef.current = audio;
        setPlaying(track.id);
    };

    useEffect(() => {
        return () => { audioRef.current?.pause(); };
    }, []);

    const handleDelete = async (id, force = false) => {
        const r = await fetch(`${base}/api/library/tracks/${encodeURIComponent(id)}?force=${force}`, { method: 'DELETE' });
        if (!r.ok) return;
        const data = await r.json();
        if (data.blocked) {
            setDeleteConfirm({ id, used_by: data.used_by });
        } else {
            setDeleteConfirm(null);
            load();
        }
    };

    return (
        <div className="et-library-view">
            <div className="et-library-head">
                <h2 className="et-studio-h2">Tracks</h2>
                <GhostButton
                    type="button"
                    className="et-studio-btn et-studio-btn--primary"
                    onClick={() => onOpenModal?.('track', null)}
                >
                    <Icons.Plus className="w-3.5 h-3.5 mr-1.5" /> New track
                </GhostButton>
            </div>
            {tracks.length === 0 && <p className="et-studio-muted">No tracks in the library yet.</p>}
            <ul className="et-library-list">
                {tracks.map((t) => (
                    <li key={t.id} className="et-library-row" onClick={() => onOpenModal?.('track', t)}>
                        {deleteConfirm?.id === t.id ? (
                            <div className="et-library-delete-confirm" onClick={(e) => e.stopPropagation()}>
                                <span className="et-library-delete-warn">
                                    Linked by: {deleteConfirm.used_by.join(', ')}
                                </span>
                                <div className="et-library-row__actions">
                                    <GhostButton
                                        type="button"
                                        className="et-studio-btn et-studio-btn--sm et-studio-btn--danger"
                                        onClick={() => handleDelete(t.id, true)}
                                    >
                                        Force Delete
                                    </GhostButton>
                                    <GhostButton
                                        type="button"
                                        className="et-studio-btn et-studio-btn--sm"
                                        onClick={() => setDeleteConfirm(null)}
                                    >
                                        Cancel
                                    </GhostButton>
                                </div>
                            </div>
                        ) : (
                            <>
                                <div className="et-library-row__info">
                                    <GhostButton
                                        type="button"
                                        className={`et-audio-preview ${playing === t.id ? 'et-audio-preview--playing' : ''}`}
                                        onClick={(e) => { e.stopPropagation(); togglePlay(t); }}
                                        title={playing === t.id ? 'Stop' : 'Play'}
                                    >
                                        {playing === t.id ? '⏹' : '▶'}
                                    </GhostButton>
                                    <div className="et-library-row__main-content">
                                        <span className="et-library-row__name">{t.name}</span>
                                        <div className="et-library-row__meta">
                                            {(t.tags || []).map((tag) => (
                                                <span key={tag} className="et-library-tag">{tag}</span>
                                            ))}
                                            {(t.used_by || []).length > 0 && (
                                                <span className="et-library-used-by">
                                                    Linked: {t.used_by.length}
                                                </span>
                                            )}
                                        </div>
                                    </div>
                                </div>
                                <div className="et-library-row__actions">
                                    <GhostButton
                                        type="button"
                                        className="et-studio-btn et-studio-btn--sm et-studio-btn--danger"
                                        onClick={(e) => { e.stopPropagation(); handleDelete(t.id); }}
                                        title="Delete track"
                                    >
                                        <Icons.Trash className="w-3.5 h-3.5" />
                                    </GhostButton>
                                </div>
                            </>
                        )}
                    </li>
                ))}
            </ul>
        </div>
    );
}
