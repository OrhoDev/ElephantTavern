import { useCallback, useEffect, useState } from 'react';
import GhostButton from '../components/ui/GhostButton';
import { EtRow, EtRowItem, EtRowList, EtRowTag } from '../components/ui/EtRow';
import { Icons } from '../components/ui/Icons';

export default function ItemLibrary({ apiBase, onOpenModal, onRefreshToken }) {
    const base = apiBase.replace(/\/$/, '');
    const [items, setItems] = useState([]);
    const [deleteConfirm, setDeleteConfirm] = useState(null);

    const load = useCallback(async () => {
        try {
            const r = await fetch(`${base}/api/library/items`);
            if (r.ok) setItems(await r.json());
        } catch { /* */ }
    }, [base]);

    useEffect(() => { load(); }, [load, onRefreshToken]);

    const handleDelete = async (id, force = false) => {
        const r = await fetch(`${base}/api/library/items/${encodeURIComponent(id)}?force=${force}`, { method: 'DELETE' });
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
                <h2 className="et-studio-h2">Items</h2>
                <GhostButton
                    type="button"
                    className="et-studio-btn et-studio-btn--primary"
                    onClick={() => onOpenModal?.('item', null)}
                >
                    New item
                </GhostButton>
            </div>
            {items.length === 0 && <p className="et-studio-muted">None.</p>}
            <EtRowList>
                {items.map((it) => (
                    <EtRowItem key={it.id}>
                        <EtRow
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
                                            className="et-studio-btn et-studio-btn--sm et-studio-btn--danger"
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
                                <>
                                    <span className="et-row__title">{it.name}</span>
                                    <div className="et-row__meta">
                                        {it.slot ? <EtRowTag>{it.slot}</EtRowTag> : null}
                                        {(it.tags || []).map((tag) => (
                                            <EtRowTag key={tag}>{tag}</EtRowTag>
                                        ))}
                                        {(it.used_by || []).length > 0 ? (
                                            <span className="et-row-used-by">
                                                Linked: {it.used_by.length}
                                            </span>
                                        ) : null}
                                    </div>
                                </>
                            )}
                        </EtRow>
                    </EtRowItem>
                ))}
            </EtRowList>
        </div>
    );
}
