import { useCallback, useEffect, useState } from 'react';
import GhostButton from '../components/ui/GhostButton';
import { EtRow, EtRowItem, EtRowList, EtRowTag } from '../components/ui/EtRow';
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
                    New technique
                </GhostButton>
            </div>
            {techniques.length === 0 && <p className="et-studio-muted">None.</p>}
            <EtRowList>
                {techniques.map((t) => (
                    <EtRowItem key={t.id}>
                        <EtRow
                            clickable={deleteConfirm?.id !== t.id}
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
                                            className="et-studio-btn et-studio-btn--sm et-studio-btn--danger"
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
                                <>
                                    <span className="et-row__title">{t.name}</span>
                                    <div className="et-row__meta">
                                        {t.cost ? <EtRowTag>{t.cost}</EtRowTag> : null}
                                        {(t.tags || []).map((tag) => (
                                            <EtRowTag key={tag}>{tag}</EtRowTag>
                                        ))}
                                        {(t.used_by || []).length > 0 ? (
                                            <span className="et-row-used-by">
                                                Linked: {t.used_by.length}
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
