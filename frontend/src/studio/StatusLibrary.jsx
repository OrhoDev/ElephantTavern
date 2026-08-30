import { useCallback, useEffect, useMemo, useState } from 'react';
import GhostButton from '../components/ui/GhostButton';
import PrimaryButton from '../components/ui/PrimaryButton';
import { EtRow, EtRowItem, EtRowLine, EtRowList, EtRowTag } from '../components/ui/EtRow';
import { Icons } from '../components/ui/Icons';
import JsonPageToggle from './components/JsonPageToggle';
import StudioJsonWorkspace from './components/StudioJsonWorkspace';
import StudioListSearch from './components/StudioListSearch';
import { entriesObjectFromJson, postLibraryImport } from './utils/jsonBulk';
import { filterBySearch } from './utils/studioListFilter';

export default function StatusLibrary({ apiBase, onOpenModal, onRefreshToken }) {
    const base = apiBase.replace(/\/$/, '');
    const [items, setItems] = useState([]);
    const [importBusy, setImportBusy] = useState(false);
    const [jsonOpen, setJsonOpen] = useState(false);
    const [jsonText, setJsonText] = useState('');
    const [jsonErr, setJsonErr] = useState('');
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

    const runImport = async () => {
        setJsonErr('');
        try {
            const parsed = JSON.parse(jsonText);
            setImportBusy(true);
            const entries = entriesObjectFromJson(parsed);
            await postLibraryImport(base, 'status', entries);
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
                <h2 className="et-studio-h2">Status effects</h2>
                <div className="et-library-head__actions">
                    <JsonPageToggle
                        open={jsonOpen}
                        onToggle={() => {
                            setJsonOpen((v) => !v);
                            setJsonErr('');
                        }}
                        title="Import status.json"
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
                            onClick={() => onOpenModal?.('status', null)}
                        >
                            New status
                        </PrimaryButton>
                    )}
                </div>
            </div>
            {jsonOpen ? (
                <StudioJsonWorkspace
                    value={jsonText}
                    onChange={(e) => { setJsonText(e.target.value); setJsonErr(''); }}
                    error={jsonErr}
                    placeholder={'{\n  "bleeding": {\n    "name": "Bleeding",\n    "description": "Open wound — loses HP each turn.",\n    "tags": ["injury", "dot"],\n    "mechanics": {\n      "block_techniques": false,\n      "tick": { "mode": "lose", "amount": 5, "stat": "hp" },\n      "duration_default": 3,\n      "auto_expire": true\n    }\n  }\n}'}
                />
            ) : (
                <>
                    <p className="et-studio-muted">
                        Icons for HUD status tiles.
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
                </>
            )}
        </div>
    );
}
