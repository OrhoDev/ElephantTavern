import { useCallback, useEffect, useMemo, useState } from 'react';
import GhostButton from '../components/ui/GhostButton';
import PrimaryButton from '../components/ui/PrimaryButton';
import { EtRow, EtRowItem, EtRowLine, EtRowList, EtRowTag } from '../components/ui/EtRow';
import { Icons } from '../components/ui/Icons';
import StudioListSearch from './components/StudioListSearch';
import { filterBySearch } from './utils/studioListFilter';

export default function StatusLibrary({ apiBase, onOpenModal, onRefreshToken }) {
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
            const r = await fetch(`${base}/api/library/status`);
            if (r.ok) setItems(await r.json());
        } catch { /* */ }
    }, [base]);

    useEffect(() => { load(); }, [load, onRefreshToken]);

    const handleDelete = async (id) => {
        const r = await fetch(`${base}/api/library/status/${encodeURIComponent(id)}`, { method: 'DELETE' });
        if (r.ok) load();
    };

    return (
        <div className="et-library-view">
            <div className="et-library-head">
                <h2 className="et-studio-h2">Status effects</h2>
                <div className="et-library-head__actions">
                    <PrimaryButton
                        type="button"
                        className="et-studio-btn et-studio-btn--primary"
                        onClick={() => onOpenModal?.('status', null)}
                    >
                        New status
                    </PrimaryButton>
                </div>
            </div>
            <p className="et-studio-muted">
                Upload an icon image here — play HUD tiles use it for matching status names (initials only if none).
            </p>
            {!items.length && <p className="et-studio-muted">None.</p>}
            {items.length > 0 ? (
                <StudioListSearch
                    value={search}
                    onChange={setSearch}
                    placeholder="Search status effects…"
                    className="et-studio-library-search"
                    aria-label="Search status effects"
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
                            clickable
                            lead={it.image ? (
                                <img src={`${base}${it.image}`} alt="" className="et-row__thumb" />
                            ) : null}
                            onClick={() => onOpenModal?.('status', it)}
                            actions={(
                                <GhostButton
                                    type="button"
                                    className="et-icon-action et-icon-action--remove"
                                    onClick={(e) => { e.stopPropagation(); handleDelete(it.id); }}
                                    title="Delete status effect"
                                    aria-label="Delete status effect"
                                >
                                    <Icons.Trash aria-hidden />
                                </GhostButton>
                            )}
                        >
                            <EtRowLine title={it.name}>
                                {(it.tags || []).map((tag) => (
                                    <EtRowTag key={tag}>{tag}</EtRowTag>
                                ))}
                            </EtRowLine>
                        </EtRow>
                    </EtRowItem>
                ))}
            </EtRowList>
        </div>
    );
}
