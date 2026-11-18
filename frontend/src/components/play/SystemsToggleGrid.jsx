import {
    SYSTEM_TOGGLE_META,
    SYSTEM_TOGGLE_ORDER,
} from '../../utils/playProfile';

function ToggleRow({
    systemKey,
    checked,
    disabled = false,
    onToggle,
}) {
    const meta = SYSTEM_TOGGLE_META[systemKey] || { label: systemKey, blurb: '' };
    return (
        <label
            className={`et-home-deploy-systems__opt${disabled ? ' is-disabled' : ''}`}
            title={meta.blurb || undefined}
        >
            <span className="et-home-deploy-systems__opt-row">
                <input
                    type="checkbox"
                    checked={!!checked}
                    disabled={disabled}
                    onChange={() => onToggle(systemKey)}
                />
                <span className="et-home-deploy-systems__opt-label">{meta.label}</span>
            </span>
            {meta.blurb ? (
                <span className="et-home-deploy-systems__blurb">{meta.blurb}</span>
            ) : null}
        </label>
    );
}

function NumberRow({
    systemKey,
    value,
    onChange,
}) {
    const meta = SYSTEM_TOGGLE_META[systemKey] || { label: systemKey, blurb: '' };
    return (
        <label className="et-home-deploy-systems__opt et-home-deploy-systems__number" title={meta.blurb || undefined}>
            <span className="et-home-deploy-systems__opt-label">{meta.label}</span>
            {meta.blurb ? (
                <span className="et-home-deploy-systems__blurb et-home-deploy-systems__blurb--flush">{meta.blurb}</span>
            ) : null}
            <input
                type="number"
                min={0}
                className="et-home-deploy-search"
                value={value}
                onChange={(e) => {
                    const n = Math.max(0, parseInt(e.target.value, 10) || 0);
                    onChange(systemKey, n);
                }}
            />
        </label>
    );
}

/**
 * Shared Deploy / Look supplemental systems grid with plain-language labels.
 */
export default function SystemsToggleGrid({
    systems,
    onToggle,
    onNumberChange = null,
    showEncounters = true,
}) {
    const keys = SYSTEM_TOGGLE_ORDER.filter((key) => (
        key !== 'encounters' || showEncounters
    ));

    return (
        <div className="et-home-deploy-systems__grid">
            {keys.map((key) => {
                const disabled = (
                    (key === 'inventory_emergent' && !systems.inventory)
                    || (key === 'analyst_fast_path' && !!systems.analyst_strict)
                );
                return (
                    <ToggleRow
                        key={key}
                        systemKey={key}
                        checked={!!systems[key]}
                        disabled={disabled}
                        onToggle={onToggle}
                    />
                );
            })}
            {showEncounters && systems.encounters && onNumberChange ? (
                <>
                    <NumberRow
                        systemKey="encounter_max_arrivals"
                        value={systems.encounter_max_arrivals ?? 2}
                        onChange={onNumberChange}
                    />
                    <NumberRow
                        systemKey="encounter_cooldown_turns"
                        value={systems.encounter_cooldown_turns ?? 8}
                        onChange={onNumberChange}
                    />
                </>
            ) : null}
        </div>
    );
}
