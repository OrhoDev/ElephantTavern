import { useCallback, useEffect, useMemo, useState } from 'react';
import GhostButton from '../components/ui/GhostButton';
import PrimaryButton from '../components/ui/PrimaryButton';
import { EtRow, EtRowItem, EtRowLine, EtRowList } from '../components/ui/EtRow';
import { Icons } from '../components/ui/Icons';
import StudioListSearch from './components/StudioListSearch';
import { filterBySearch } from './utils/studioListFilter';

export default function BarLibrary({ apiBase, onOpenModal, onRefreshToken }) {
    const base = apiBase.replace(/\/$/, '');
    const [items, setItems] = useState([]);
    const [search, setSearch] = useState('');

    const visibleItems = useMemo(() => {
        return filterBySearch(items, search, ['name', 'id', 'description']).sort((a, b) =>
            String(a.name || a.id || '').localeCompare(String(b.name || b.id || '')),
        );
    }, [items, search]);

    const load = useCallback(async () => {
        try {
            const r = await fetch(`${base}/api/library/bars`);
            if (r.ok) setItems(await r.json());
        } catch { /* */ }
    }, [base]);

    useEffect(() => { load(); }, [load, onRefreshToken]);

    const handleDelete = async (id) => {
        const r = await fetch(`${base}/api/library/bars/${encodeURIComponent(id)}`, { method: 'DELETE' });
        if (r.ok) load();
    };

    return (
        <div className="et-library-view">
            <div className="et-library-head">
                <h2 className="et-studio-h2">Bars</h2>
                <div className="et-library-head__actions">
                    <PrimaryButton
                        type="button"
                        className="et-studio-btn et-studio-btn--primary"
                        onClick={() => onOpenModal('bar', null)}
                    >
                        New bar
                    </PrimaryButton>
                </div>
            </div>
            <StudioListSearch value={search} onChange={setSearch} placeholder="Search bars…" />
            <EtRowList>
                {visibleItems.map((item) => (
                    <EtRowItem key={item.id}>
                        <EtRow
                            size="sm"
                            clickable
                            onClick={() => onOpenModal('bar', item)}
                            actions={(
                                <GhostButton
                                    type="button"
                                    className="et-icon-action et-icon-action--remove"
                                    title="Delete bar"
                                    aria-label={`Delete ${item.name || item.id}`}
                                    onClick={(e) => {
                                        e.stopPropagation();
                                        void handleDelete(item.id);
                                    }}
                                >
                                    <Icons.Trash aria-hidden />
                                </GhostButton>
                            )}
                        >
                            <EtRowLine title={item.name || item.id} />
                        </EtRow>
                    </EtRowItem>
                ))}
            </EtRowList>
        </div>
    );
}
