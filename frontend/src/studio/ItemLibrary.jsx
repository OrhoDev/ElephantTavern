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

export default function ItemLibrary({ apiBase, onOpenModal, onRefreshToken }) {
    const { notify } = useNotifications();
    const base = apiBase.replace(/\/$/, '');
    const [items, setItems] = useState([]);
    const [deleteConfirm, setDeleteConfirm] = useState(null);
    const [importBusy, setImportBusy] = useState(false);
    const [jsonOpen, setJsonOpen] = useState(false);
    const [jsonText, setJsonText] = useState('');
    const [jsonErr, setJsonErr] = useState('');
    const [search, setSearch] = useState('');

    const visibleItems = useMemo(() => {
        return filterBySearch(items, search, ['name', 'id', 'slot']).sort((a, b) =>
            String(a.name || a.id || '').localeCompare(String(b.name || b.id || '')),
        );
    }, [items, search]);

    const load = useCallback(async () => {
        try {
            const r = await fetch(`${base}/api/library/items`);
            if (r.ok) setItems(await r.json());
        } catch { /* */ }
    }, [base]);

    useEffect(() => { load(); }, [load, onRefreshToken]);

    const handleDelete = async (id, force = false) => {
        try {
            const r = await fetch(`${base}/api/library/items/${encodeURIComponent(id)}?force=${force}`, { method: 'DELETE' });
            if (!r.ok) {
                notify("Couldn't delete that item.", 'error');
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
            notify("Couldn't delete that item.", 'error');
        }
    };

    const runImport = async () => {
        setJsonErr('');
        try {
            const parsed = JSON.parse(jsonText);
            setImportBusy(true);
            const entries = entriesObjectFromJson(parsed);
            await postLibraryImport(base, 'items', entries);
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
                <h2 className="et-studio-h2">Items</h2>
                <div className="et-library-head__actions">
                    <JsonPageToggle
                        open={jsonOpen}
                        onToggle={() => {
                            setJsonOpen((v) => !v);
                            setJsonErr('');
                        }}
                        title="Import items.json"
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
                            onClick={() => onOpenModal?.('item', null)}
                        >
                            New item
                        </PrimaryButton>
                    )}
                </div>
            </div>
            {jsonOpen ? (
                <StudioJsonWorkspace
                    value={jsonText}
                    onChange={(e) => { setJsonText(e.target.value); setJsonErr(''); }}
                    error={jsonErr}
                    placeholder={'{\n  "ash-filter-mask": {\n    "name": "Ash-filter mask",\n    "slot": "face"\n  }\n}'}
                />
            ) : (
                <>
                    {!items.length && <p className="et-studio-muted">None.</p>}
                    {items.length > 0 ? (
                        <StudioListSearch
                            value={search}
                            onChange={setSearch}
                            placeholder="Search items…"
                            className="et-studio-library-search"
                            aria-label="Search items"
                        />
                    ) : null}
                    {items.length > 0 && !visibleItems.length ? (
                        <p className="et-studio-muted">No matches.</p>
                    ) : null}
                    <EtRowList>
                        {visibleItems.map((it) => (
                            <EtRowItem key={it.id}>
                                <EtRow
                                    size="sm"
                                    clickable={deleteConfirm?.id !== it.id}
                                    lead={it.image ? (
                                        <img src={`${base}${it.image}`} alt="" className="et-row__thumb" />
                                    ) : null}
                                    onClick={() => {
                                        if (deleteConfirm?.id !== it.id) onOpenModal?.('item', it);
                                    }}
                                    actions={deleteConfirm?.id === it.id ? null : (
                                        <GhostButton
                                            type="button"
                                            className="et-icon-action et-icon-action--remove"
                                            onClick={(e) => { e.stopPropagation(); handleDelete(it.id); }}
                                            title="Delete item"
                                            aria-label="Delete item"
                                        >
                                            <Icons.Trash aria-hidden />
                                        </GhostButton>
                                    )}
                                >
                                    {deleteConfirm?.id === it.id ? (
                                        <div className="et-row-delete-confirm" onClick={(e) => e.stopPropagation()}>
                                            <span className="et-row-delete-warn">
                                                Linked by: {deleteConfirm.used_by.join(', ')}
                                            </span>
                                            <div className="et-row__actions">
                                                <GhostButton
                                                    type="button"
                                                    className="et-studio-btn et-studio-btn--sm et-studio-btn--danger et-btn--danger"
                                                    onClick={() => handleDelete(it.id, true)}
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
                                            title={it.name}
                                            trail={(it.used_by || []).length > 0 ? `Linked: ${it.used_by.length}` : null}
                                        >
                                            {it.slot ? <EtRowTag>{it.slot}</EtRowTag> : null}
                                            {(it.tags || []).map((tag) => (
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
