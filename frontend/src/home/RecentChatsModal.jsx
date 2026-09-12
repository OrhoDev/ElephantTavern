import { useCallback, useMemo } from 'react';
import HomeCardButton from '../components/ui/HomeCardButton';
import HomeSessionCardShell from './HomeSessionCardMenu';
import HomeBrowseModal from './HomeBrowseModal';

/**
 * Full-list browse for saved chats (Home shelf only shows a short preview).
 */
export default function RecentChatsModal({
    chats = [],
    getPortrait,
    renderInfo,
    monogram,
    menuDisabled = false,
    onClose,
    onOpen,
    onRename,
    onExport,
    onDelete,
}) {
    const filterItem = useCallback((chat, q) => {
        const title = String(chat.title || '').toLowerCase();
        const world = String(chat.world || '').toLowerCase();
        const pc = String(chat.user_character || '').toLowerCase();
        const target = String(chat.target_character_id || chat.target_character_name || '').toLowerCase();
        return title.includes(q) || world.includes(q) || pc.includes(q) || target.includes(q);
    }, []);

    const getItemKey = useCallback((chat) => chat.session_id, []);

    const renderItem = useCallback(
        (chat, key) => {
            const portrait = typeof getPortrait === 'function' ? getPortrait(chat) : '';
            return (
                <HomeSessionCardShell
                    key={key}
                    className="et-home-session-card-wrap--browse"
                    menuDisabled={menuDisabled}
                    onRename={() => onRename?.(chat.session_id, chat.title)}
                    onExport={() => onExport?.(chat.session_id)}
                    onDelete={() => onDelete?.(chat.session_id)}
                >
                    <HomeCardButton
                        type="button"
                        className="et-home-card et-home-card--browse"
                        disabled={menuDisabled}
                        onClick={() => onOpen?.(chat.session_id)}
                    >
                        <div className="et-home-card__body">
                            {portrait ? (
                                <div
                                    className="et-home-card__img"
                                    style={{ backgroundImage: `url(${portrait})` }}
                                />
                            ) : (
                                <div className="et-home-card__monogram">
                                    {typeof monogram === 'function' ? monogram(chat) : '?'}
                                </div>
                            )}
                        </div>
                        {typeof renderInfo === 'function' ? renderInfo(chat) : (
                            <div className="et-home-card__info">
                                <span className="et-home-card__title">{chat.title}</span>
                                <span className="et-home-card__sub">{chat.world || 'Chat'}</span>
                            </div>
                        )}
                    </HomeCardButton>
                </HomeSessionCardShell>
            );
        },
        [getPortrait, menuDisabled, monogram, onDelete, onExport, onOpen, onRename, renderInfo],
    );

    const items = useMemo(() => (Array.isArray(chats) ? chats : []), [chats]);

    return (
        <HomeBrowseModal
            title="All chats"
            titleId="et-browse-chats-title"
            searchPlaceholder="Search by title, world, or character…"
            searchAriaLabel="Search chats"
            items={items}
            filterItem={filterItem}
            getItemKey={getItemKey}
            noun="chat"
            emptyHint="No chats match."
            onClose={onClose}
            renderItem={renderItem}
        />
    );
}
