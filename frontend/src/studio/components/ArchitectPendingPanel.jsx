import GhostButton from '../../components/ui/GhostButton';
import { joinMeta } from '../../utils/inlineText';
import { EtRow, EtRowItem, EtRowLine, EtRowList } from '../../components/ui/EtRow';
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

function SuggestionRow({
    title,
    trail = null,
    preview = null,
    onAccept,
    onDismiss,
    acceptLabel = 'Add',
    acceptBusy = false,
}) {
    return (
        <EtRowItem>
            <EtRow
                size="sm"
                className="et-row--stacked"
                actions={(
                    <>
                        {onAccept ? (
                            <GhostButton
                                type="button"
                                className="et-icon-action"
                                disabled={acceptBusy}
                                onClick={onAccept}
                                title={acceptLabel}
                                aria-label={acceptLabel}
                            >
                                <Icons.Plus aria-hidden />
                            </GhostButton>
                        ) : null}
                        {onDismiss ? (
                            <GhostButton
                                type="button"
                                className="et-icon-action et-icon-action--remove"
                                onClick={onDismiss}
                                title="Dismiss"
                                aria-label="Dismiss suggestion"
                            >
                                <Icons.X aria-hidden />
                            </GhostButton>
                        ) : null}
                    </>
                )}
            >
                <div className="et-architect-suggest__body">
                    <EtRowLine title={title} trail={trail} />
                    {preview ? (
                        <span className="et-architect-suggest__preview">{preview}</span>
                    ) : null}
                </div>
            </EtRow>
        </EtRowItem>
    );
}

function BlockHeader({ label, count, onAcceptAll, acceptAllLabel, acceptBusy, hint = null }) {
    return (
        <div className="et-studio-architect-pending__block-head">
            <div>
                <h3 className="et-studio-h3 et-studio-architect-pending__label">
                    {label}
                    {count > 0 ? (
                        <span className="et-studio-architect-pending__count">{count}</span>
                    ) : null}
                </h3>
                {hint ? (
                    <p className="et-studio-muted et-studio-architect-pending__hint">{hint}</p>
                ) : null}
            </div>
            {onAcceptAll && count > 0 ? (
                <GhostButton
                    type="button"
                    className="et-studio-btn et-studio-btn--sm et-studio-architect-pending__accept-all"
                    disabled={acceptBusy}
                    onClick={onAcceptAll}
                >
                    {acceptBusy ? 'Accepting…' : acceptAllLabel}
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
    provisionHint = 'Creates library entries and links them to this world',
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
    return (
        <section className="et-studio-section et-studio-architect-pending">
            <div className="et-studio-architect-pending__header">
                <div>
                    <h3 className="et-studio-h3 et-studio-architect-pending__title">Architect suggestions</h3>
                    {pendingCount > 0 ? (
                        <p className="et-studio-muted et-studio-architect-pending__subtitle">
                            {pendingCount}
                            {' '}
                            pending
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
                    The right panel was filled from your prose. Skim it and save when ready.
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
                                {': '}
                                <span className="et-studio-muted">{previewText(worldDraft.intro_message, 80)}</span>
                            </li>
                        ) : null}
                        {worldDraft.system_directive ? (
                            <li>
                                <code className="et-studio-code">system_directive</code>
                                {': '}
                                <span className="et-studio-muted">{previewText(worldDraft.system_directive)}</span>
                            </li>
                        ) : null}
                        {worldDraft.narrator_style ? (
                            <li>
                                <code className="et-studio-code">narrator_style</code>
                                {': '}
                                <span className="et-studio-muted">{previewText(worldDraft.narrator_style)}</span>
                            </li>
                        ) : null}
                        {Object.entries(worldDraft.terminology || {}).filter(([, v]) => v).map(([k, v]) => (
                            <li key={k}>
                                <code className="et-studio-code">{k}</code>
                                {': '}
                                {v}
                            </li>
                        ))}
                        {worldDraft.forbidden_words?.length ? (
                            <li>
                                <code className="et-studio-code">forbidden_words</code>
                                {': '}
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
                    <EtRowList className="et-architect-suggest-list">
                        {sections.map((s, i) => (
                            <SuggestionRow
                                key={`${s.key}-${i}`}
                                title={sectionLabel(s.key)}
                                trail={s.key || null}
                                preview={previewText(s.text, 72)}
                                acceptLabel="Add to lore"
                                onAccept={onAcceptSection ? () => onAcceptSection(s, i) : null}
                                onDismiss={onDismissSection ? () => onDismissSection(i) : null}
                            />
                        ))}
                    </EtRowList>
                </div>
            ) : null}

            {hasSchema ? (
                <div className="et-studio-architect-pending__block">
                    <BlockHeader
                        label="Character schema fields"
                        count={schemaSuggest.length}
                        hint="Adds a field definition to this world. Fill in values on each character."
                    />
                    <EtRowList className="et-architect-suggest-list">
                        {schemaSuggest.map((s, i) => (
                            <SuggestionRow
                                key={`${s.name}-${i}`}
                                title={s.name}
                                trail={s.type || 'text'}
                                acceptLabel="Add field"
                                onAccept={onAddSchemaField ? () => onAddSchemaField(s, i) : null}
                                onDismiss={onDismissSchema ? () => onDismissSchema(i) : null}
                            />
                        ))}
                    </EtRowList>
                </div>
            ) : null}

            {hasTechniques ? (
                <div className="et-studio-architect-pending__block">
                    <BlockHeader
                        label="Techniques"
                        count={techniqueSuggest.length}
                        onAcceptAll={onAcceptAllTechniques}
                        acceptAllLabel="Accept all"
                        acceptBusy={acceptBusy}
                        hint={provisionHint}
                    />
                    <EtRowList className="et-architect-suggest-list">
                        {techniqueSuggest.map((t, i) => (
                            <SuggestionRow
                                key={`${t.name}-${i}`}
                                title={t.name}
                                trail={joinMeta([t.cost, formatTags(t.tags)]) || null}
                                preview={t.description
                                    ? previewText(t.description, 90)
                                    : previewText(
                                        joinMeta([t.root_concept, t.mechanism, t.output]),
                                        90,
                                    ) || null}
                                acceptLabel="Provision & link"
                                acceptBusy={acceptBusy}
                                onAccept={onAcceptTechnique ? () => onAcceptTechnique(t, i) : null}
                                onDismiss={onDismissTechnique ? () => onDismissTechnique(i) : null}
                            />
                        ))}
                    </EtRowList>
                </div>
            ) : null}

            {hasItems ? (
                <div className="et-studio-architect-pending__block">
                    <BlockHeader
                        label="Items"
                        count={itemSuggest.length}
                        onAcceptAll={onAcceptAllItems}
                        acceptAllLabel="Accept all"
                        acceptBusy={acceptBusy}
                        hint={provisionHint}
                    />
                    <EtRowList className="et-architect-suggest-list">
                        {itemSuggest.map((it, i) => (
                            <SuggestionRow
                                key={`${it.name}-${i}`}
                                title={it.name}
                                trail={it.slot || null}
                                preview={it.prompt_blurb
                                    ? previewText(it.prompt_blurb, 72)
                                    : previewText(it.description, 90) || null}
                                acceptLabel="Provision & link"
                                acceptBusy={acceptBusy}
                                onAccept={onAcceptItem ? () => onAcceptItem(it, i) : null}
                                onDismiss={onDismissItem ? () => onDismissItem(i) : null}
                            />
                        ))}
                    </EtRowList>
                </div>
            ) : null}
        </section>
    );
}
