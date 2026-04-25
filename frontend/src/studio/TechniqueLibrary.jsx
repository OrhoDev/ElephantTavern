import { useCallback, useEffect, useState } from 'react';
import GhostButton from '../components/ui/GhostButton';
import { Icons } from '../components/ui/Icons';

export default function TechniqueLibrary({ apiBase, onOpenModal, onRefreshToken }) {
    const base = apiBase.replace(/\/$/, '');
    const [techniques, setTechniques] = useState([]);
    const [deleteConfirm, setDeleteConfirm] = useState(null);

    const load = useCallback(async () => {
        try {
            const r = await fetch(`${base}/api/library/techniques`);
            if (r.ok) setTechniques(await r.json());
        } catch { /* */ }
    }, [base]);

    useEffect(() => { load(); }, [load, onRefreshToken]);

    const handleDelete = async (id, force = false) => {
        const r = await fetch(`${base}/api/library/techniques/${encodeURIComponent(id)}?force=${force}`, { method: 'DELETE' });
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
                <h2 className="et-studio-h2">Techniques</h2>
                <GhostButton
                    type="button"
                    className="et-studio-btn et-studio-btn--primary"
                    onClick={() => onOpenModal?.('technique', null)}
                >
                    <Icons.Plus className="w-3.5 h-3.5 mr-1.5" /> New technique
                </GhostButton>
            </div>
            {techniques.length === 0 && <p className="et-studio-muted">No techniques in the library yet.</p>}
            <ul className="et-library-list">
                {techniques.map((t) => (
                    <li key={t.id} className="et-library-row" onClick={() => onOpenModal?.('technique', t)}>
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
                                    <div className="et-library-row__main-content">
                                        <span className="et-library-row__name">{t.name}</span>
                                        <div className="et-library-row__meta">
                                            {t.cost && <span className="et-library-tag">{t.cost}</span>}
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
                                        title="Delete technique"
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
