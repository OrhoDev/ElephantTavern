import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { useNotifications } from '../context/NotificationContext';
import GhostButton from '../components/ui/GhostButton';
import PrimaryButton from '../components/ui/PrimaryButton';
import { EtRow, EtRowItem, EtRowLine, EtRowList, EtRowTag } from '../components/ui/EtRow';
import { Icons } from '../components/ui/Icons';
import { JsonPageToggle, StudioJsonWorkspace } from './components/StudioJsonEdit';
import StudioListSearch from './components/StudioListSearch';
import { entriesObjectFromJson, postLibraryImport } from './utils/jsonBulk';
import { filterBySearch } from './utils/studioListFilter';

export default function TrackLibrary({ apiBase, onOpenModal, onRefreshToken }) {
    const { notify } = useNotifications();
    const base = apiBase.replace(/\/$/, '');
    const [tracks, setTracks] = useState([]);
    const [deleteConfirm, setDeleteConfirm] = useState(null);
    const [playing, setPlaying] = useState(null);
    const [search, setSearch] = useState('');
    const [importBusy, setImportBusy] = useState(false);
    const [jsonOpen, setJsonOpen] = useState(false);
    const [jsonText, setJsonText] = useState('');
    const [jsonErr, setJsonErr] = useState('');
    const audioRef = useRef(null);

    const visibleTracks = useMemo(() => {
        return filterBySearch(tracks, search, ['name', 'id', 'file']).sort((a, b) =>
            String(a.name || a.id || '').localeCompare(String(b.name || b.id || '')),
        );
    }, [tracks, search]);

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
        try {
            const r = await fetch(`${base}/api/library/tracks/${encodeURIComponent(id)}?force=${force}`, { method: 'DELETE' });
            if (!r.ok) {
                notify("Couldn't delete that track.", 'error');
                return;
            }
        const data = await r.json();
        if (data.blocked) {
            setDeleteConfirm({ id, used_by: data.used_by });
        } else {
            setDeleteConfirm(null);
            load();
        }
        } catch {
            notify("Couldn't delete that track.", 'error');
        }
    };

    const runImport = async () => {
        setJsonErr('');
        try {
            const parsed = JSON.parse(jsonText);
            setImportBusy(true);
            const entries = entriesObjectFromJson(parsed);
            const out = await postLibraryImport(base, 'tracks', entries);
            await load();
            const missing = Array.isArray(out?.missing_file) ? out.missing_file : [];
            if (missing.length) {
                setJsonErr(
                    `Imported ${out.count || 0}. Missing audio for: ${missing.join(', ')} `
                    + '(files must exist under library/tracks/).',
                );
            } else {
                setJsonText('');
                setJsonOpen(false);
            }
        } catch (e) {
            setJsonErr(e?.message || 'Invalid JSON');
        } finally {
            setImportBusy(false);
        }
    };

    return (
        <div className={`et-library-view ${jsonOpen ? 'is-json-mode' : ''}`}>
            <div className="et-library-head">
                <h2 className="et-studio-h2">Tracks</h2>
                <div className="et-library-head__actions">
                    <JsonPageToggle
                        open={jsonOpen}
                        onToggle={() => {
                            setJsonOpen((v) => !v);
                            setJsonErr('');
                        }}
                        title="Import tracks.json metadata"
                    />
                    {jsonOpen ? (
                        <PrimaryButton
                            type="button"
                            className="et-studio-btn et-studio-btn--primary"
                            disabled={!jsonText.trim() || importBusy}
                            onClick={() => { void runImport(); }}
                        >
                            {importBusy ? 'Importing…' : 'Import'}
                        </PrimaryButton>
                    ) : (
                        <PrimaryButton
                            type="button"
                            className="et-studio-btn et-studio-btn--primary"
                            onClick={() => onOpenModal?.('track', null)}
                        >
                            New track
                        </PrimaryButton>
                    )}
                </div>
            </div>
            {jsonOpen ? (
                <>
                    <p className="et-studio-muted">
                        Metadata only — audio files must already exist under library/tracks/.
                    </p>
                    <StudioJsonWorkspace
                        value={jsonText}
                        onChange={(e) => { setJsonText(e.target.value); setJsonErr(''); }}
                        error={jsonErr}
                        placeholder={'{\n  "ember-market-day": {\n    "name": "Ember Market Day",\n    "file": "ember-market-day.mp3",\n    "tags": ["day", "market"]\n  }\n}'}
                    />
                </>
            ) : (
                <>
                    {tracks.length === 0 && <p className="et-studio-muted">None.</p>}
                    {tracks.length > 0 ? (
                        <StudioListSearch
                            value={search}
                            onChange={setSearch}
                            placeholder="Search tracks…"
                            className="et-studio-library-search"
                            aria-label="Search tracks"
                        />
                    ) : null}
                    {tracks.length > 0 && !visibleTracks.length ? (
                        <p className="et-studio-muted">No matches.</p>
                    ) : null}
                    <EtRowList>
                        {visibleTracks.map((t) => (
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
                </>
            )}
        </div>
    );
}
