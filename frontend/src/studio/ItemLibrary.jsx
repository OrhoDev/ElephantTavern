import { useCallback, useEffect, useState } from 'react';
import GhostButton from '../components/ui/GhostButton';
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
            {items.length === 0 && <p className="et-studio-muted">No items in the library yet.</p>}
            <ul className="et-library-list">
                {items.map((it) => (
                    <li key={it.id} className="et-library-row" onClick={() => onOpenModal?.('item', it)}>
                        {deleteConfirm?.id === it.id ? (
                            <div className="et-library-delete-confirm" onClick={(e) => e.stopPropagation()}>
                                <span className="et-library-delete-warn">
                                    Linked by: {deleteConfirm.used_by.join(', ')}
                                </span>
                                <div className="et-library-row__actions">
                                    <GhostButton
                                        type="button"
                                        className="et-studio-btn et-studio-btn--sm et-studio-btn--danger"
                                        onClick={() => handleDelete(it.id, true)}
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
                                    {it.image ? (
                                        <img
                                            src={`${base}${it.image}`}
                                            alt=""
                                            className="et-library-row__thumb"
                                        />
                                    ) : null}
                                    <div className="et-library-row__main-content">
                                        <span className="et-library-row__name">{it.name}</span>
                                        <div className="et-library-row__meta">
                                            {it.slot && <span className="et-library-tag">{it.slot}</span>}
                                            {(it.tags || []).map((tag) => (
                                                <span key={tag} className="et-library-tag">{tag}</span>
                                            ))}
                                            {(it.used_by || []).length > 0 && (
                                                <span className="et-library-used-by">
                                                    Linked: {it.used_by.length}
                                                </span>
                                            )}
                                        </div>
                                    </div>
                                </div>
                                <div className="et-library-row__actions">
                                    <GhostButton
                                        type="button"
                                        className="et-studio-btn et-studio-btn--sm et-studio-btn--danger"
                                        onClick={(e) => { e.stopPropagation(); handleDelete(it.id); }}
                                        title="Delete item"
                                    >
                                        <Icons.X className="w-3.5 h-3.5" />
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
