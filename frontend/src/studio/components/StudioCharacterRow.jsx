import { useState } from 'react';
import { EtRow, EtRowItem } from '../../components/ui/EtRow';
import { initialsFromLabel } from '../../utils/initials';
import { resolvePortraitUrl, withChatAvatarSize } from '../../utils/portraitUrl';

/** Lead avatar for Studio character EtRows (thumb or monogram). */
export function StudioCharacterLead({
    entry = null,
    name = '',
    apiBase = '',
    worldId = '',
}) {
    const label = String(name || entry?.name || entry?.char_id || entry?.char_key || '').trim();
    const raw = entry?.portrait_url || entry?.portrait || '';
    const resolved = withChatAvatarSize(
        resolvePortraitUrl(raw, apiBase, worldId || entry?.world_id || ''),
    );
    const [broken, setBroken] = useState(false);
    const showImg = Boolean(resolved) && !broken;

    if (showImg) {
        return (
            <img
                src={resolved}
                alt=""
                className="et-row__thumb"
                onError={() => setBroken(true)}
            />
        );
    }
    return (
        <span className="et-row__thumb et-row__thumb--mono" aria-hidden>
            {initialsFromLabel(label)}
        </span>
    );
}

/**
 * Unified Studio cast/character list row with portrait.
 * Same chrome as catalog item rows (EtRow sm + thumb + EtRowLine).
 */
export default function StudioCharacterRow({
    entry = null,
    name = '',
    apiBase = '',
    worldId = '',
    title = null,
    trail = null,
    titleAttr = '',
    actions = null,
    onClick = null,
    children = null,
}) {
    const label = String(
        title || name || entry?.name || entry?.char_id || entry?.char_key || '',
    ).trim();
    return (
        <EtRowItem>
            <EtRow
                size="sm"
                clickable={Boolean(onClick)}
                onClick={onClick || undefined}
                lead={(
                    <StudioCharacterLead
                        entry={entry}
                        name={label}
                        apiBase={apiBase}
                        worldId={worldId}
                    />
                )}
                actions={actions}
            >
                {children || (
                    <div className="et-row__line">
                        <span className="et-row__title" title={titleAttr || undefined}>
                            {label}
                        </span>
                        {trail ? <span className="et-row__trail">{trail}</span> : null}
                    </div>
                )}
            </EtRow>
        </EtRowItem>
    );
}
