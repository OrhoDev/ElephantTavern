import { useRef } from 'react';
import { UploadSimple } from '@phosphor-icons/react';
import { Icons } from '../../components/ui/Icons';
import { LIBRARY_ICON_ENTRIES, LibraryGlyph } from '../../utils/libraryIcons';

/**
 * Craft-style entity header: square art + live meta, icon strip.
 * `facts` = [{ label, value }] shown as "Label: value" lines.
 */
export default function CraftEntityHeader({
    kind = 'item',
    title = '',
    description = '',
    facts = null,
    meta = '',
    imageSrc = '',
    iconName = '',
    busy = false,
    onPickFile,
    onPickIcon,
    onClearArt,
}) {
    const fileRef = useRef(null);

    const titleText = String(title || '').trim();
    const descText = String(description || '').trim();
    const hasArt = Boolean(imageSrc) || Boolean(iconName);

    const kindLabel = kind === 'technique' ? 'Technique' : kind === 'status' ? 'Status' : 'Item';
    const titlePlaceholder = `${kindLabel} name`;
    const descPlaceholder = 'Description';

    const factRows = Array.isArray(facts) && facts.length
        ? facts.map((f) => ({
            label: String(f?.label || '').trim(),
            value: String(f?.value ?? '').trim(),
        })).filter((f) => f.label)
        : null;

    const openFilePicker = () => {
        if (!busy) fileRef.current?.click();
    };

    return (
        <div className="et-craft-header">
            <div className="et-craft-header__row">
                <div className="et-craft-header__art-col">
                    <button
                        type="button"
                        className={`et-craft-header__art${hasArt ? ' has-art' : ''}${busy ? ' is-busy' : ''}`}
                        aria-label={hasArt ? `Change ${kindLabel.toLowerCase()} art` : `Upload ${kindLabel.toLowerCase()} art`}
                        disabled={busy}
                        onClick={openFilePicker}
                    >
                        {imageSrc ? (
                            <img src={imageSrc} alt="" className="et-craft-header__img" />
                        ) : iconName ? (
                            <LibraryGlyph iconName={iconName} size={36} className="et-craft-header__glyph" />
                        ) : (
                            <span className="et-craft-header__art-empty">
                                <UploadSimple size={22} weight="regular" aria-hidden />
                                <span className="et-craft-header__art-hint">Upload</span>
                            </span>
                        )}
                        {hasArt && onClearArt ? (
                            <span
                                role="button"
                                tabIndex={0}
                                className="et-craft-header__clear"
                                title="Clear art"
                                aria-label="Clear art"
                                onMouseDown={(e) => e.preventDefault()}
                                onClick={(e) => {
                                    e.preventDefault();
                                    e.stopPropagation();
                                    if (!busy) onClearArt();
                                }}
                                onKeyDown={(e) => {
                                    if (e.key === 'Enter' || e.key === ' ') {
                                        e.preventDefault();
                                        e.stopPropagation();
                                        if (!busy) onClearArt();
                                    }
                                }}
                            >
                                <Icons.X aria-hidden />
                            </span>
                        ) : null}
                    </button>
                    <input
                        ref={fileRef}
                        type="file"
                        accept="image/*"
                        className="et-craft-header__file"
                        onChange={(e) => {
                            const file = e.target.files?.[0];
                            e.target.value = '';
                            if (file) onPickFile?.(file);
                        }}
                    />
                </div>

                <div className="et-craft-header__meta">
                    <div className={`et-craft-header__title${titleText ? '' : ' is-placeholder'}`}>
                        {titleText || titlePlaceholder}
                    </div>
                    <div className={`et-craft-header__desc${descText ? '' : ' is-placeholder'}`}>
                        {descText
                            ? (descText.length > 160 ? `${descText.slice(0, 157)}…` : descText)
                            : descPlaceholder}
                    </div>
                    {factRows ? (
                        <div className="et-craft-header__facts">
                            {factRows.filter((row) => row.value).map((row) => (
                                <div key={row.label} className="et-craft-header__fact">
                                    <span className="et-craft-header__fact-label">{row.label}:</span>{' '}
                                    <span className="et-craft-header__fact-value">{row.value}</span>
                                </div>
                            ))}
                        </div>
                    ) : meta ? (
                        <div className="et-craft-header__facts">{meta}</div>
                    ) : null}
                </div>
            </div>

            <div className="et-craft-header__icons" role="listbox" aria-label="Icon library">
                <span className="et-craft-header__icons-label">Icons</span>
                <div className="et-craft-header__icons-row">
                    {LIBRARY_ICON_ENTRIES.map((entry) => {
                        const selected = iconName === entry.id && !imageSrc;
                        const Icon = entry.Icon;
                        return (
                            <button
                                key={entry.id}
                                type="button"
                                role="option"
                                aria-selected={selected}
                                className={`et-craft-header__icon-btn${selected ? ' is-selected' : ''}`}
                                title={entry.label}
                                aria-label={entry.label}
                                disabled={busy}
                                onMouseDown={(e) => e.preventDefault()}
                                onClick={() => onPickIcon?.(entry.id)}
                            >
                                <Icon size={18} weight={selected ? 'fill' : 'duotone'} aria-hidden />
                            </button>
                        );
                    })}
                </div>
            </div>
        </div>
    );
}
