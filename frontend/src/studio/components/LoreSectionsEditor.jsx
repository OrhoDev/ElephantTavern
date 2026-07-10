import { useState, useRef } from 'react';
import GhostButton from '../../components/ui/GhostButton';
import { Icons } from '../../components/ui/Icons';
import CustomSelect from '../../components/ui/CustomSelect';
import StudioPanelGroup from './StudioPanelGroup';
import { JsonToggleButton, JsonEditorPane } from './JsonPasteImport';
import { useDebouncedEffect } from '../utils/useDebouncedEffect';
import { loreSectionsFromJson, mergeLoreSectionRows, sanitizeLoreSections, jsonEditorValue, WORLD_JSON_EXAMPLES, validateLoreImport } from '../utils/_worldImport';

const SECTION_PRESETS = [
    { key: 'setting', label: 'Setting' },
    { key: 'factions', label: 'Factions' },
    { key: 'physics', label: 'Physics / rules' },
    { key: 'physics_and_combat', label: 'Physics & combat' },
    { key: 'locations', label: 'Locations' },
    { key: 'items_and_inventory', label: 'Items & inventory' },
];

export function loreSectionsFromWorldRules(wr) {
    const out = [];
    const skip = new Set(['intro_message', 'world_name']);
    for (const [k, v] of Object.entries(wr || {})) {
        if (k === 'sections' && v && typeof v === 'object' && !Array.isArray(v)) {
            for (const [sk, sv] of Object.entries(v)) {
                if (typeof sv === 'string' && sv.trim()) out.push({ key: sk, text: sv });
            }
            continue;
        }
        if (skip.has(k) || typeof v !== 'string' || !v.trim()) continue;
        out.push({ key: k, text: v });
    }
    return out;
}

function sectionLabel(row) {
    const key = String(row.key || '').trim();
    if (key) return key;
    return 'Untitled section';
}

function loreObjectFromSections(rows) {
    const obj = {};
    for (const row of rows || []) {
        const k = String(row.key || '').trim();
        if (k) obj[k] = String(row.text || '');
    }
    return obj;
}

export default function LoreSectionsEditor({
    sections,
    onChange,
    onJsonPersist,
    onJsonModeChange,
}) {
    const [openIndex, setOpenIndex] = useState(null);
    const [jsonMode, setJsonMode] = useState(false);
    const [jsonText, setJsonText] = useState('');
    const [jsonErr, setJsonErr] = useState('');
    const sectionsRef = useRef(sections);
    sectionsRef.current = sections;

    const setJsonModeTracked = (next) => {
        setJsonMode(next);
        onJsonModeChange?.(next);
    };

    const update = (i, patch) => onChange(sections.map((row, j) => (j === i ? { ...row, ...patch } : row)));

    const remove = (i) => {
        onChange(sections.filter((_, j) => j !== i));
        setOpenIndex((prev) => {
            if (prev === null) return null;
            if (prev === i) return null;
            if (prev > i) return prev - 1;
            return prev;
        });
    };

    const add = (key = '') => {
        const next = [...sections, { key, text: '' }];
        onChange(next);
        setOpenIndex(next.length - 1);
    };

    const applyJsonToForm = (parsed) => {
        const incoming = sanitizeLoreSections(loreSectionsFromJson(parsed));
        onChange(mergeLoreSectionRows(sectionsRef.current, incoming));
    };

    const enterJsonMode = () => {
        setJsonText(jsonEditorValue(loreObjectFromSections(sections)));
        setJsonErr('');
        setJsonModeTracked(true);
    };

    const exitJsonMode = () => {
        if (jsonText.trim()) {
            try {
                const parsed = JSON.parse(jsonText);
                const err = validateLoreImport(parsed);
                if (err) {
                    setJsonErr(err);
                } else if (parsed && typeof parsed === 'object' && !Array.isArray(parsed)) {
                    applyJsonToForm(parsed);
                    setJsonErr('');
                }
            } catch (e) {
                setJsonErr(e?.message || 'Invalid JSON');
            }
        }
        setJsonModeTracked(false);
    };

    const toggleJson = () => {
        if (jsonMode) exitJsonMode();
        else enterJsonMode();
    };

    useDebouncedEffect(() => {
        if (!jsonMode || !jsonText.trim()) return;
        try {
            const parsed = JSON.parse(jsonText);
            const err = validateLoreImport(parsed);
            if (err) {
                setJsonErr(err);
                return;
            }
            if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed) || !Object.keys(parsed).length) {
                return;
            }
            if (typeof onJsonPersist === 'function') {
                void (async () => {
                    const persistErr = await onJsonPersist(parsed);
                    if (typeof persistErr === 'string' && persistErr) setJsonErr(persistErr);
                    else setJsonErr('');
                })();
            } else {
                applyJsonToForm(parsed);
                setJsonErr('');
            }
        } catch (e) {
            setJsonErr(e?.message || 'Invalid JSON');
        }
    }, [jsonMode, jsonText, onJsonPersist], 700);

    return (
        <StudioPanelGroup
            title="Lore sections"
            defaultOpen={false}
            actions={<JsonToggleButton active={jsonMode} onClick={toggleJson} title="Edit world.json" />}
        >
            {jsonMode ? (
                <JsonEditorPane
                    value={jsonText}
                    onChange={(e) => { setJsonText(e.target.value); setJsonErr(''); }}
                    error={jsonErr}
                    placeholder={WORLD_JSON_EXAMPLES.world}
                />
            ) : (
                <>
                    <p className="et-studio-muted et-studio-field__hint">
                        One topic per section, section id becomes the key in world.json (like <code>factions</code>), text can be prose or lists
                    </p>
                    <details className="et-studio-schema-example">
                        <summary className="et-studio-muted et-studio-schema-example__summary">Example</summary>
                        <pre className="et-studio-lore-example">{`Section id: factions

Text:
1. Sex Bob-omb - indie band (Stephen, Kim, Scott).
2. League of Evil Exes - syndicate of Ramona's exes.
3. The Clash at Demonhead - sell-out band led by Envy Adams.`}</pre>
                    </details>
                    <div className="et-studio-lore-presets">
                        {SECTION_PRESETS.map((p) => (
                            <GhostButton
                                key={p.key}
                                type="button"
                                className="et-studio-btn et-studio-btn--sm"
                                disabled={sections.some((s) => s.key === p.key)}
                                onClick={() => add(p.key)}
                                title={`Add ${p.label} section`}
                            >
                                <Icons.Plus className="et-studio-chip__icon" aria-hidden />
                                {p.label}
                            </GhostButton>
                        ))}
                        <GhostButton
                            type="button"
                            className="et-studio-btn et-studio-btn--sm"
                            onClick={() => add('')}
                            title="Add custom section"
                        >
                            <Icons.Plus className="et-studio-chip__icon" aria-hidden />
                            Custom
                        </GhostButton>
                    </div>
                    <div className="et-studio-panel-group-list">
                        {sections.length === 0 ? (
                            <p className="et-studio-muted">No sections yet, use the buttons above to add one</p>
                        ) : null}
                        {sections.map((row, i) => (
                            <StudioPanelGroup
                                key={`${row.key}-${i}`}
                                nested
                                row
                                rowLg
                                flush
                                title={sectionLabel(row)}
                                trail={!row.text?.trim() ? 'Empty' : null}
                                open={openIndex === i}
                                onOpenChange={(next) => setOpenIndex(next ? i : null)}
                            >
                                <label className="et-studio-field et-studio-field--inline">
                                    <span className="et-studio-field__l">Section id</span>
                                    <input
                                        className="et-studio-input et-studio-input--sm"
                                        value={row.key}
                                        placeholder="factions"
                                        spellCheck={false}
                                        onChange={(e) => update(i, { key: e.target.value })}
                                    />
                                </label>
                                <label className="et-studio-field">
                                    <span className="et-studio-field__l">Text</span>
                                    <textarea
                                        className="et-studio-textarea et-studio-textarea--lore"
                                        rows={8}
                                        value={row.text}
                                        placeholder={'Mid-2000s Toronto. Winters are brutal...\n\n1. Sex Bob-omb - indie band...\n2. League of Evil Exes - ...'}
                                        onChange={(e) => update(i, { text: e.target.value })}
                                    />
                                </label>
                                <div className="et-studio-panel-group__actions">
                                    <GhostButton
                                        type="button"
                                        className="et-icon-action et-icon-action--remove"
                                        onClick={() => remove(i)}
                                        title="Remove section"
                                        aria-label="Remove section"
                                    >
                                        <Icons.Trash aria-hidden />
                                    </GhostButton>
                                </div>
                            </StudioPanelGroup>
                        ))}
                    </div>
                </>
            )}
        </StudioPanelGroup>
    );
}
