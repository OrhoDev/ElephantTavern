import { useCallback, useEffect, useMemo, useState } from 'react';
import { useNotifications } from '../context/NotificationContext';
import GhostButton from '../components/ui/GhostButton';
import PrimaryButton from '../components/ui/PrimaryButton';
import { EtRow, EtRowItem, EtRowLine, EtRowList, EtRowTag } from '../components/ui/EtRow';
import { Icons } from '../components/ui/Icons';
import { JsonPageToggle, StudioJsonWorkspace } from './components/StudioJsonEdit';
import StudioListSearch from './components/StudioListSearch';
import { entriesObjectFromJson, postLibraryImport } from './utils/jsonBulk';
import { filterBySearch } from './utils/studioListFilter';

export default function TechniqueLibrary({ apiBase, onOpenModal, onRefreshToken }) {
    const { notify } = useNotifications();
    const base = apiBase.replace(/\/$/, '');
    const [techniques, setTechniques] = useState([]);
    const [deleteConfirm, setDeleteConfirm] = useState(null);
    const [importBusy, setImportBusy] = useState(false);
    const [jsonOpen, setJsonOpen] = useState(false);
    const [jsonText, setJsonText] = useState('');
    const [jsonErr, setJsonErr] = useState('');
    const [search, setSearch] = useState('');

    const visibleTechniques = useMemo(() => {
        return filterBySearch(techniques, search, ['name', 'id']).sort((a, b) =>
            String(a.name || a.id || '').localeCompare(String(b.name || b.id || '')),
        );
    }, [techniques, search]);

    const load = useCallback(async () => {
        try {
            const r = await fetch(`${base}/api/library/techniques`);
            if (r.ok) setTechniques(await r.json());
        } catch { /* */ }
    }, [base]);

    useEffect(() => { load(); }, [load, onRefreshToken]);

    const handleDelete = async (id, force = false) => {
        try {
            const r = await fetch(`${base}/api/library/techniques/${encodeURIComponent(id)}?force=${force}`, { method: 'DELETE' });
            if (!r.ok) {
                notify("Couldn't delete that technique.", 'error');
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
            notify("Couldn't delete that technique.", 'error');
        }
    };

    const runImport = async () => {
        setJsonErr('');
        try {
            const parsed = JSON.parse(jsonText);
            setImportBusy(true);
            const entries = entriesObjectFromJson(parsed);
            await postLibraryImport(base, 'techniques', entries);
            await load();
            setJsonText('');
            setJsonOpen(false);
        } catch (e) {
            setJsonErr(e?.message || 'Invalid JSON');
        } finally {
            setImportBusy(false);
        }
    };

    return (
        <div className={`et-library-view ${jsonOpen ? 'is-json-mode' : ''}`}>
            <div className="et-library-head">
                <h2 className="et-studio-h2">Techniques</h2>
                <div className="et-library-head__actions">
                    <JsonPageToggle
                        open={jsonOpen}
                        onToggle={() => {
                            setJsonOpen((v) => !v);
                            setJsonErr('');
                        }}
                        title="Import techniques.json"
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
                            onClick={() => onOpenModal?.('technique', null)}
                        >
                            New technique
                        </PrimaryButton>
                    )}
                </div>
            </div>
            {jsonOpen ? (
                <StudioJsonWorkspace
                    value={jsonText}
                    onChange={(e) => { setJsonText(e.target.value); setJsonErr(''); }}
                    error={jsonErr}
                    placeholder={'{\n  "domain-expansion": {\n    "name": "Domain Expansion",\n    "description": "..."\n  }\n}'}
                />
            ) : (
                <>
                    {!techniques.length && <p className="et-studio-muted">None.</p>}
                    {techniques.length > 0 ? (
                        <StudioListSearch
                            value={search}
                            onChange={setSearch}
                            placeholder="Search techniques…"
                            className="et-studio-library-search"
                            aria-label="Search techniques"
                        />
                    ) : null}
                    {techniques.length > 0 && !visibleTechniques.length ? (
                        <p className="et-studio-muted">No matches.</p>
                    ) : null}
                    <EtRowList>
                        {visibleTechniques.map((t) => (
                            <EtRowItem key={t.id}>
                                <EtRow
                                    size="sm"
                                    clickable={deleteConfirm?.id !== t.id}
                                    lead={t.image ? (
                                        <img src={`${base}${t.image}`} alt="" className="et-row__thumb" />
                                    ) : null}
                                    onClick={() => {
                                        if (deleteConfirm?.id !== t.id) onOpenModal?.('technique', t);
                                    }}
                                    actions={deleteConfirm?.id === t.id ? null : (
                                        <GhostButton
                                            type="button"
                                            className="et-icon-action et-icon-action--remove"
                                            onClick={(e) => { e.stopPropagation(); handleDelete(t.id); }}
                                            title="Delete technique"
                                            aria-label="Delete technique"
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
                                            {t.cost ? <EtRowTag>{t.cost}</EtRowTag> : null}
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
