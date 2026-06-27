import { useMemo, useState } from 'react';
import GhostButton from '../components/ui/GhostButton';
import HomeCardButton from '../components/ui/HomeCardButton';
import { resolvePortraitUrl } from '../utils/portraitUrl';

function catalogPersonaImageUrl(persona, apiBase) {
    if (!persona || typeof persona !== 'object') return '';
    return resolvePortraitUrl(persona.portrait, apiBase, persona.world_id || '');
}

function personaShelfWorldLabel(worldId, worlds) {
    const id = String(worldId || '').trim();
    if (!id || id === 'standalone') return 'Library';
    const match = (worlds || []).find((w) => String(w.id || '').trim() === id);
    return String(match?.display_name || id).trim() || id;
}

function personaCardSubtitle(persona, worlds) {
    const linked = Array.isArray(persona?.linked_worlds)
        ? persona.linked_worlds.map((w) => String(w || '').trim()).filter(Boolean)
        : [];
    if (linked.length === 1) return personaShelfWorldLabel(linked[0], worlds);
    if (linked.length > 1) {
        return linked.map((w) => personaShelfWorldLabel(w, worlds)).join(', ');
    }
    const wid = String(persona?.world_id || '').trim();
    if (!wid || wid === 'standalone') return 'Library';
    return personaShelfWorldLabel(wid, worlds);
}

export default function CharacterBrowseModal({
    personas = [],
    worlds = [],
    apiBase,
    onClose,
    onPick,
}) {
    const [query, setQuery] = useState('');

    const filtered = useMemo(() => {
        const q = query.trim().toLowerCase();
        const list = Array.isArray(personas) ? personas : [];
        if (!q) return list;
        return list.filter((p) => {
            const name = String(p.name || '').toLowerCase();
            const key = String(p.char_key || '').toLowerCase();
            const world = String(p.world_id || '').toLowerCase();
            return name.includes(q) || key.includes(q) || world.includes(q);
        });
    }, [personas, query]);

    return (
        <div className="et-home-deploy-overlay" role="dialog" aria-modal="true" aria-labelledby="et-browse-chars-title">
            <button type="button" className="et-home-deploy-backdrop" onClick={onClose} aria-label="Close" />
            <div className="et-home-deploy-panel et-home-deploy-panel--browse">
                <div className="et-home-deploy-head">
                    <h2 id="et-browse-chars-title" className="et-home-deploy-title">
                        Browse characters
                    </h2>
                    <GhostButton
                        type="button"
                        className="et-home-deploy-close et-icon-action"
                        onClick={onClose}
                        aria-label="Close"
                    >
                        ×
                    </GhostButton>
                </div>
                <input
                    className="et-home-browse-search"
                    placeholder="Search by name or world…"
                    value={query}
                    onChange={(e) => setQuery(e.target.value)}
                    aria-label="Search characters"
                    autoFocus
                />
                <div className="et-home-browse-grid">
                    {filtered.length === 0 ? (
                        <p className="et-home-deploy-hint">No characters match. Import a card or create one in Studio.</p>
                    ) : (
                        filtered.map((p) => {
                            const portrait = catalogPersonaImageUrl(p, apiBase);
                            const initials =
                                p.name
                                    ?.split(' ')
                                    .map((n) => n[0])
                                    .join('')
                                    .substring(0, 2)
                                    .toUpperCase() || '?';
                            return (
                                <HomeCardButton
                                    key={`${p.world_id}::${p.char_key}`}
                                    type="button"
                                    className="et-home-card et-home-card--persona et-home-card--browse"
                                    onClick={() => onPick(p)}
                                >
                                    <div className="et-home-card__body">
                                        {portrait ? (
                                            <div
                                                className="et-home-card__img"
                                                style={{ backgroundImage: `url(${portrait})` }}
                                            />
                                        ) : (
                                            <div className="et-home-card__monogram">{initials}</div>
                                        )}
                                    </div>
                                    <div className="et-home-card__info">
                                        <span className="et-home-card__title">{p.name}</span>
                                        <span className="et-home-card__sub">{personaCardSubtitle(p, worlds)}</span>
                                    </div>
                                </HomeCardButton>
                            );
                        })
                    )}
                </div>
            </div>
        </div>
    );
}
