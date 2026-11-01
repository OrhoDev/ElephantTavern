import GhostButton from '../../components/ui/GhostButton';
import { joinMeta } from '../../utils/inlineText';
import { EtRow, EtRowItem, EtRowLine, EtRowList } from '../../components/ui/EtRow';
import { Icons } from '../../components/ui/Icons';
import { joinNarratorBrief } from '../utils/_worldImport';

function sectionLabel(key) {
    return String(key || '')
        .replace(/_/g, ' ')
        .replace(/\b\w/g, (c) => c.toUpperCase());
}

function previewText(text, max = 100) {
    const s = String(text || '').replace(/\s+/g, ' ').trim();
    if (s.length <= max) return s;
    const slice = s.slice(0, max);
    const space = slice.lastIndexOf(' ');
    const cut = space > Math.floor(max * 0.6) ? slice.slice(0, space) : slice;
    return `${cut.trim()}…`;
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
    locationSuggest = [],
    characterSuggest = [],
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
    onAcceptLocation,
    onDismissLocation,
    onAcceptAllLocations,
    onAcceptCharacter,
    onDismissCharacter,
    onAcceptAllCharacters,
    onDismissAll,
    acceptBusy = false,
    formFilled = false,
}) {
    const narratorOrders = joinNarratorBrief(
        worldDraft?.system_directive,
        worldDraft?.narrator_style,
    );
    const hasDraft = Boolean(
        worldDraft
        && (
            narratorOrders
            || worldDraft.intro_message
            || (worldDraft.forbidden_words && worldDraft.forbidden_words.length)
            || Object.values(worldDraft.terminology || {}).some(Boolean)
        ),
    );
    const hasSections = sections.length > 0;
    const hasSchema = schemaSuggest.length > 0;
    const hasTechniques = techniqueSuggest.length > 0;
    const hasItems = itemSuggest.length > 0;
    const hasLocations = locationSuggest.length > 0;
    const hasCharacters = characterSuggest.length > 0;
    const hasAny = hasDraft || hasSections || hasSchema || hasTechniques || hasItems || hasLocations || hasCharacters;

    if (!hasAny) return null;

    const pendingCount = sections.length + schemaSuggest.length + techniqueSuggest.length + itemSuggest.length + locationSuggest.length + characterSuggest.length;
    return (
        <section className="et-studio-section et-studio-architect-pending">
            <div className="et-studio-architect-pending__header">
                <div>
                    <h3 className="et-studio-h3 et-studio-architect-pending__title">Generated suggestions</h3>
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
                        {narratorOrders ? (
                            <li>
                                <code className="et-studio-code">narrator orders</code>
                                {': '}
                                <span className="et-studio-muted">{previewText(narratorOrders)}</span>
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

            {hasLocations ? (
                <div className="et-studio-architect-pending__block">
                    <BlockHeader
                        label="Locations"
                        count={locationSuggest.length}
                        onAcceptAll={onAcceptAllLocations}
                        acceptAllLabel="Add all"
                        acceptBusy={acceptBusy}
                    />
                    <EtRowList className="et-architect-suggest-list">
                        {locationSuggest.map((row, i) => (
                            <SuggestionRow
                                key={`${row.name}-${i}`}
                                title={row.name}
                                trail={row.parent || null}
                                preview={previewText(row.description, 90) || null}
                                acceptLabel="Add location"
                                onAccept={onAcceptLocation ? () => onAcceptLocation(row, i) : null}
                                onDismiss={onDismissLocation ? () => onDismissLocation(i) : null}
                            />
                        ))}
                    </EtRowList>
                </div>
            ) : null}

            {hasCharacters ? (
                <div className="et-studio-architect-pending__block">
                    <BlockHeader
                        label="Characters"
                        count={characterSuggest.length}
                        onAcceptAll={onAcceptAllCharacters}
                        acceptAllLabel="Stage all"
                        acceptBusy={acceptBusy}
                    />
                    <EtRowList className="et-architect-suggest-list">
                        {characterSuggest.map((row, i) => (
                            <SuggestionRow
                                key={`${row.name}-${i}`}
                                title={row.name}
                                trail={row.personality ? previewText(row.personality, 40) : null}
                                preview={previewText(row.background, 90) || null}
                                acceptLabel="Stage character"
                                onAccept={onAcceptCharacter ? () => onAcceptCharacter(row, i) : null}
                                onDismiss={onDismissCharacter ? () => onDismissCharacter(i) : null}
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
