import { useCallback, useEffect, useRef, useState } from 'react';
import GhostButton from '../components/ui/GhostButton';
import PrimaryButton from '../components/ui/PrimaryButton';
import { EtRow, EtRowItem, EtRowLine, EtRowList, EtRowTag } from '../components/ui/EtRow';
import { Icons } from '../components/ui/Icons';
import JsonPasteImport from './components/JsonPasteImport';
import { entriesObjectFromJson, postLibraryImport } from './utils/jsonBulk';

export default function TrackLibrary({ apiBase, onOpenModal, onRefreshToken }) {
    const base = apiBase.replace(/\/$/, '');
    const [tracks, setTracks] = useState([]);
    const [deleteConfirm, setDeleteConfirm] = useState(null);
    const [playing, setPlaying] = useState(null);
    const [importBusy, setImportBusy] = useState(false);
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

    const handleImport = async (parsed) => {
        setImportBusy(true);
        try {
            const entries = entriesObjectFromJson(parsed);
            await postLibraryImport(base, 'tracks', entries);
            await load();
        } finally {
            setImportBusy(false);
        }
    };

    return (
        <div className="et-library-view">
            <div className="et-library-head">
                <h2 className="et-studio-h2">Tracks</h2>
                <div className="et-library-head__actions">
                    <JsonPasteImport
                        panelTitle="tracks metadata"
                        hint="Metadata only. Audio files must already be in library/tracks/."
                        placeholder={'{\n  "battle-theme": {\n    "name": "Battle",\n    "file": "battle.mp3",\n    "tags": ["combat"]\n  }\n}'}
                        applyLabel="Import"
                        busy={importBusy}
                        onApply={handleImport}
                    />
                    <PrimaryButton
                        type="button"
                        className="et-studio-btn et-studio-btn--primary"
                        onClick={() => onOpenModal?.('track', null)}
                    >
                        New track
                    </PrimaryButton>
                </div>
            </div>
            {tracks.length === 0 && <p className="et-studio-muted">None.</p>}
            <EtRowList>
                {tracks.map((t) => (
                    <EtRowItem key={t.id}>
                        <EtRow
                            size="sm"
                            clickable={deleteConfirm?.id !== t.id}
                            lead={deleteConfirm?.id !== t.id ? (
                                <GhostButton
                                    type="button"
                                    className={`et-audio-preview ${playing === t.id ? 'et-audio-preview--playing' : ''}`}
                                    onClick={(e) => { e.stopPropagation(); togglePlay(t); }}
                                    title={playing === t.id ? 'Stop' : 'Play'}
                                    aria-label={playing === t.id ? 'Stop track' : 'Play track'}
                                >
                                    {playing === t.id ? <Icons.Pause aria-hidden /> : <Icons.Play aria-hidden />}
                                </GhostButton>
                            ) : null}
                            onClick={() => {
                                if (deleteConfirm?.id !== t.id) onOpenModal?.('track', t);
                            }}
                            actions={deleteConfirm?.id === t.id ? null : (
                                <GhostButton
                                    type="button"
                                    className="et-icon-action et-icon-action--remove"
                                    onClick={(e) => { e.stopPropagation(); handleDelete(t.id); }}
                                    title="Delete track"
                                    aria-label="Delete track"
                                >
                                    <Icons.Trash aria-hidden />
                                </GhostButton>
                            )}
                        >
                            {deleteConfirm?.id === t.id ? (
                                <div className="et-row-delete-confirm" onClick={(e) => e.stopPropagation()}>
                                    <span className="et-row-delete-warn">
                                        Linked by: {deleteConfirm.used_by.join(', ')}
                                    </span>
                                    <div className="et-row__actions">
                                        <GhostButton
                                            type="button"
                                            className="et-studio-btn et-studio-btn--sm et-studio-btn--danger et-btn--danger"
                                            onClick={() => handleDelete(t.id, true)}
                                        >
                                            Force delete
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
                                <EtRowLine
                                    title={t.name}
                                    trail={(t.used_by || []).length > 0 ? `Linked: ${t.used_by.length}` : null}
                                >
                                    {(t.tags || []).map((tag) => (
                                        <EtRowTag key={tag}>{tag}</EtRowTag>
                                    ))}
                                </EtRowLine>
                            )}
                        </EtRow>
                    </EtRowItem>
                ))}
            </EtRowList>
        </div>
    );
}
