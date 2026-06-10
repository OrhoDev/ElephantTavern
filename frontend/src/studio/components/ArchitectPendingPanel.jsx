import GhostButton from '../../components/ui/GhostButton';
import { Icons } from '../../components/ui/Icons';

function sectionLabel(key) {
    return String(key || '')
        .replace(/_/g, ' ')
        .replace(/\b\w/g, (c) => c.toUpperCase());
}

function previewText(text, max = 100) {
    const s = String(text || '');
    return s.length > max ? `${s.slice(0, max)}…` : s;
}

function formatTags(tags) {
    if (!Array.isArray(tags) || !tags.length) return '';
    return tags.slice(0, 4).join(', ');
}

function SuggestionChip({
    children,
    onAccept,
    onDismiss,
    acceptLabel = 'Add',
    acceptBusy = false,
    acceptIcon: AcceptIcon = Icons.Plus,
    checked = true,
    onToggleChecked,
    showCheckbox = false,
}) {
    return (
        <div className={`et-studio-chip et-studio-architect-chip${showCheckbox && !checked ? ' et-studio-architect-chip--unchecked' : ''}`}>
            {showCheckbox && onToggleChecked ? (
                <label className="et-studio-architect-chip__check">
                    <input
                        type="checkbox"
                        checked={checked}
                        onChange={onToggleChecked}
                        aria-label="Include in provision"
                    />
                </label>
            ) : null}
            <div className="et-studio-architect-chip__body">{children}</div>
            {onAccept ? (
                <GhostButton
                    type="button"
                    className="et-studio-chip__btn et-btn--icon"
                    disabled={acceptBusy}
                    onClick={onAccept}
                    title={acceptLabel}
                    aria-label={acceptLabel}
                >
                    <AcceptIcon className="et-studio-chip__icon" aria-hidden />
                </GhostButton>
            ) : null}
            {onDismiss ? (
                <GhostButton
                    type="button"
                    className="et-studio-chip__x et-btn--icon"
                    onClick={onDismiss}
                    title="Dismiss"
                    aria-label="Dismiss suggestion"
                >
                    <Icons.X className="et-studio-chip__icon" aria-hidden />
                </GhostButton>
            ) : null}
        </div>
    );
}

function BlockHeader({ label, count, onAcceptAll, acceptAllLabel, acceptBusy, checkedCount }) {
    const showBulk = onAcceptAll && (checkedCount ?? count) > 0;
    return (
        <div className="et-studio-architect-pending__block-head">
            <h3 className="et-studio-h3 et-studio-architect-pending__label">
                {label}
                {count > 0 ? (
                    <span className="et-studio-architect-pending__count">{count}</span>
                ) : null}
            </h3>
            {showBulk ? (
                <GhostButton
                    type="button"
                    className="et-studio-btn et-studio-btn--sm et-studio-architect-pending__accept-all"
                    disabled={acceptBusy}
                    onClick={onAcceptAll}
                >
                    {acceptBusy ? 'Provisioning…' : acceptAllLabel}
                </GhostButton>
            ) : null}
        </div>
    );
}

export default function ArchitectPendingPanel({
    worldDraft = null,
    sections = [],
    schemaSuggest = [],
    techniqueSuggest = [],
    itemSuggest = [],
    techniqueChecked = null,
    itemChecked = null,
    onToggleTechniqueChecked,
    onToggleItemChecked,
    onAcceptSection,
    onDismissSection,
    onAcceptAllSections,
    onAddSchemaField,
    onDismissSchema,
    onAcceptTechnique,
    onDismissTechnique,
    onAcceptAllTechniques,
    onAcceptItem,
    onDismissItem,
    onAcceptAllItems,
    onDismissAll,
    acceptBusy = false,
    formFilled = false,
}) {
    const hasDraft = Boolean(
        worldDraft
        && (
            worldDraft.system_directive
            || worldDraft.narrator_style
            || worldDraft.intro_message
            || (worldDraft.forbidden_words && worldDraft.forbidden_words.length)
            || Object.values(worldDraft.terminology || {}).some(Boolean)
        ),
    );
    const hasSections = sections.length > 0;
    const hasSchema = schemaSuggest.length > 0;
    const hasTechniques = techniqueSuggest.length > 0;
    const hasItems = itemSuggest.length > 0;
    const hasAny = hasDraft || hasSections || hasSchema || hasTechniques || hasItems;

    if (!hasAny) return null;

    const pendingCount = sections.length + schemaSuggest.length + techniqueSuggest.length + itemSuggest.length;
    const checkedTechniqueCount = techniqueChecked
        ? techniqueSuggest.filter((_, i) => techniqueChecked.has(i)).length
        : techniqueSuggest.length;
    const checkedItemCount = itemChecked
        ? itemSuggest.filter((_, i) => itemChecked.has(i)).length
        : itemSuggest.length;

    return (
        <section className="et-studio-section et-studio-architect-pending">
            <div className="et-studio-architect-pending__header">
                <div>
                    <h3 className="et-studio-h3 et-studio-architect-pending__title">Architect suggestions</h3>
                    {pendingCount > 0 ? (
                        <p className="et-studio-muted et-studio-architect-pending__subtitle">
                            {pendingCount}
                            {' '}
                            pending — check items to provision, then accept or use bulk actions.
                        </p>
                    ) : null}
                </div>
                {pendingCount > 0 && onDismissAll ? (
                    <GhostButton
                        type="button"
                        className="et-icon-action et-studio-architect-pending__dismiss-all"
                        onClick={onDismissAll}
                        title="Dismiss all suggestions"
                        aria-label="Dismiss all suggestions"
                    >
                        <Icons.X aria-hidden />
                    </GhostButton>
                ) : null}
            </div>

            {formFilled && hasDraft ? (
                <p className="et-studio-muted et-studio-architect-pending__filled">
                    Simulation fields on the right were filled from your prose. Review them, then save when ready.
                </p>
            ) : null}

            {hasDraft && !formFilled ? (
                <div className="et-studio-architect-pending__block">
                    <h3 className="et-studio-h3 et-studio-architect-pending__label">
                        Simulation package
                        <span className="et-studio-architect-pending__count">review</span>
                    </h3>
                    <ul className="et-studio-architect-pending__list">
                        {worldDraft.intro_message ? (
                            <li>
                                <code className="et-studio-code">intro</code>
                                {' — '}
                                <span className="et-studio-muted">{previewText(worldDraft.intro_message, 80)}</span>
                            </li>
                        ) : null}
                        {worldDraft.system_directive ? (
                            <li>
                                <code className="et-studio-code">system_directive</code>
                                {' — '}
                                <span className="et-studio-muted">{previewText(worldDraft.system_directive)}</span>
                            </li>
                        ) : null}
                        {worldDraft.narrator_style ? (
                            <li>
                                <code className="et-studio-code">narrator_style</code>
                                {' — '}
                                <span className="et-studio-muted">{previewText(worldDraft.narrator_style)}</span>
                            </li>
                        ) : null}
                        {Object.entries(worldDraft.terminology || {}).filter(([, v]) => v).map(([k, v]) => (
                            <li key={k}>
                                <code className="et-studio-code">{k}</code>
                                {' — '}
                                {v}
                            </li>
                        ))}
                        {worldDraft.forbidden_words?.length ? (
                            <li>
                                <code className="et-studio-code">forbidden_words</code>
                                {' — '}
                                {worldDraft.forbidden_words.slice(0, 8).join(', ')}
                                {worldDraft.forbidden_words.length > 8 ? '…' : ''}
                            </li>
                        ) : null}
                    </ul>
                </div>
            ) : null}

            {hasSections ? (
                <div className="et-studio-architect-pending__block">
                    <BlockHeader
                        label="Lore sections"
                        count={sections.length}
                        onAcceptAll={onAcceptAllSections}
                        acceptAllLabel="Add all"
                        acceptBusy={acceptBusy}
                    />
                    <div className="et-studio-chips">
                        {sections.map((s, i) => (
                            <SuggestionChip
                                key={`${s.key}-${i}`}
                                acceptLabel="Add to lore"
                                onAccept={onAcceptSection ? () => onAcceptSection(s, i) : null}
                                onDismiss={onDismissSection ? () => onDismissSection(i) : null}
                            >
                                <span className="et-studio-architect-chip__title">
                                    <code className="et-studio-code">{s.key}</code>
                                    <span className="et-studio-muted">{sectionLabel(s.key)}</span>
                                </span>
                                <span className="et-studio-muted et-studio-architect-chip__preview">
                                    {previewText(s.text, 72)}
                                </span>
                            </SuggestionChip>
                        ))}
                    </div>
                </div>
            ) : null}

            {hasSchema ? (
                <div className="et-studio-architect-pending__block">
                    <h3 className="et-studio-h3 et-studio-architect-pending__label">
                        Character schema fields
                        <span className="et-studio-architect-pending__count">{schemaSuggest.length}</span>
                    </h3>
                    <p className="et-studio-muted et-studio-architect-pending__hint">
                        Adds a field definition to this world. Per-character values go in each character&apos;s
                        {' '}
                        <strong>World fields</strong>
                        {' '}
                        tab.
                    </p>
                    <div className="et-studio-chips">
                        {schemaSuggest.map((s, i) => (
                            <SuggestionChip
                                key={`${s.name}-${i}`}
                                acceptLabel="Add field"
                                onAccept={onAddSchemaField ? () => onAddSchemaField(s, i) : null}
                                onDismiss={onDismissSchema ? () => onDismissSchema(i) : null}
                            >
                                <span className="et-studio-architect-chip__title">
                                    <strong>{s.name}</strong>
                                    <span className="et-studio-muted">
                                        {' '}
                                        (
                                        {s.type || 'text'}
                                        )
                                    </span>
                                </span>
                            </SuggestionChip>
                        ))}
                    </div>
                </div>
            ) : null}

            {hasTechniques ? (
                <div className="et-studio-architect-pending__block">
                    <BlockHeader
                        label="Techniques"
                        count={techniqueSuggest.length}
                        checkedCount={checkedTechniqueCount}
                        onAcceptAll={onAcceptAllTechniques}
                        acceptAllLabel="Provision assets & link"
                        acceptBusy={acceptBusy}
                    />
                    <div className="et-studio-chips">
                        {techniqueSuggest.map((t, i) => (
                            <SuggestionChip
                                key={`${t.name}-${i}`}
                                acceptLabel="Provision & link"
                                acceptBusy={acceptBusy}
                                showCheckbox
                                checked={techniqueChecked ? techniqueChecked.has(i) : true}
                                onToggleChecked={onToggleTechniqueChecked ? () => onToggleTechniqueChecked(i) : null}
                                onAccept={onAcceptTechnique ? () => onAcceptTechnique(t, i) : null}
                                onDismiss={onDismissTechnique ? () => onDismissTechnique(i) : null}
                            >
                                <span className="et-studio-architect-chip__title">
                                    <strong>{t.name}</strong>
                                    {t.cost ? (
                                        <span className="et-studio-muted">
                                            {' '}
                                            ·
                                            {t.cost}
                                        </span>
                                    ) : null}
                                </span>
                                {formatTags(t.tags) ? (
                                    <span className="et-studio-muted et-studio-architect-chip__meta">
                                        {formatTags(t.tags)}
                                    </span>
                                ) : null}
                                {t.description ? (
                                    <span className="et-studio-muted et-studio-architect-chip__preview">
                                        {previewText(t.description, 90)}
                                    </span>
                                ) : t.mechanism || t.output ? (
                                    <span className="et-studio-muted et-studio-architect-chip__preview">
                                        {previewText(
                                            [t.root_concept, t.mechanism, t.output].filter(Boolean).join(' · '),
                                            90,
                                        )}
                                    </span>
                                ) : null}
                            </SuggestionChip>
                        ))}
                    </div>
                </div>
            ) : null}

            {hasItems ? (
                <div className="et-studio-architect-pending__block">
                    <BlockHeader
                        label="Items"
                        count={itemSuggest.length}
                        checkedCount={checkedItemCount}
                        onAcceptAll={onAcceptAllItems}
                        acceptAllLabel="Provision assets & link"
                        acceptBusy={acceptBusy}
                    />
                    <div className="et-studio-chips">
                        {itemSuggest.map((it, i) => (
                            <SuggestionChip
                                key={`${it.name}-${i}`}
                                acceptLabel="Provision & link"
                                acceptBusy={acceptBusy}
                                showCheckbox
                                checked={itemChecked ? itemChecked.has(i) : true}
                                onToggleChecked={onToggleItemChecked ? () => onToggleItemChecked(i) : null}
                                onAccept={onAcceptItem ? () => onAcceptItem(it, i) : null}
                                onDismiss={onDismissItem ? () => onDismissItem(i) : null}
                            >
                                <span className="et-studio-architect-chip__title">
                                    <strong>{it.name}</strong>
                                    {it.slot ? (
                                        <span className="et-studio-muted">
                                            {' '}
                                            ·
                                            {it.slot}
                                        </span>
                                    ) : null}
                                </span>
                                {it.prompt_blurb ? (
                                    <span className="et-studio-muted et-studio-architect-chip__meta">
                                        {previewText(it.prompt_blurb, 72)}
                                    </span>
                                ) : null}
                                {it.description ? (
                                    <span className="et-studio-muted et-studio-architect-chip__preview">
                                        {previewText(it.description, 90)}
                                    </span>
                                ) : null}
                            </SuggestionChip>
                        ))}
                    </div>
                </div>
            ) : null}
        </section>
    );
}
