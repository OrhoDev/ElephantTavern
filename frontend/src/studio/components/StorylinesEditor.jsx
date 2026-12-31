import { useRef, useState } from 'react';
import GhostButton from '../../components/ui/GhostButton';
import { Icons } from '../../components/ui/Icons';
import { JsonToggleButton, JsonEditorPane } from './JsonPasteImport';
import StudioPanelGroup from './StudioPanelGroup';
import StudioTagsField from './StudioTagsField';
import { useDebouncedEffect } from '../utils/useDebouncedEffect';
import { jsonEditorValue, WORLD_JSON_EXAMPLES } from '../utils/_worldImport';

const BY_HAND = 'hand';
const NAME_LISTS = ['who', 'against', 'places'];
const STAGES = [
    ['Quiet', 'The Guild puts off the fee for the third time.', 'Usually nothing yet'],
    ['Signs', 'Company guards refuse work under a Guild seal.', 'Caravans wait for an escort that does not come.'],
    ['Open', 'The company closes the road with its wagons.', 'Wagons stand across the road at the gate.'],
    ['Breaking point', 'The Guild gives them until the night bell.', 'Stallholders pack up long before dark.'],
];

function toField(raw) {
    return Array.isArray(raw) ? raw.filter(Boolean).join(', ') : String(raw || '');
}

function toList(raw) {
    return String(raw || '').split(/[,;]/).map((part) => part.trim()).filter(Boolean);
}

export function normalizeStorylineRows(raw) {
    const list = Array.isArray(raw) ? raw : raw?.storylines;
    if (!Array.isArray(list)) return [];
    return list.filter((row) => row && typeof row === 'object').map((row, i) => ({
        _clientId: row._clientId || row.id || `storyline-${i}`,
        id: String(row.id || '').trim(),
        title: String(row.title || ''),
        about: String(row.about || ''),
        stages: STAGES.map((_, n) => ({
            happens: String(row.stages?.[n]?.happens || ''),
            signs: String(row.stages?.[n]?.signs || ''),
        })),
        endings: Array.isArray(row.endings) ? row.endings.filter(Boolean).join('\n') : String(row.endings || ''),
        byHand: row.starts === BY_HAND,
        starts: row.starts === BY_HAND ? '' : String(row.starts ?? ''),
        days: String(row.days ?? ''),
        who: toField(row.who),
        against: toField(row.against),
        places: toField(row.places),
    }));
}

export function serializeStorylinesForSave(rows) {
    return (rows || []).filter((row) => String(row?.title || '').trim()).map((row) => {
        const stages = row.stages.map((stage) => ({ happens: stage.happens.trim(), signs: stage.signs.trim() }));
        while (stages.length && !stages.at(-1).happens && !stages.at(-1).signs) stages.pop();
        const out = {
            title: row.title.trim(),
            about: row.about.trim(),
            stages,
            endings: row.endings.split('\n').map((line) => line.trim()).filter(Boolean),
            starts: row.byHand ? BY_HAND : Number(row.starts) || 0,
            days: Number(row.days) || null,
        };
        if (row.id) out.id = row.id;
        NAME_LISTS.forEach((key) => { out[key] = toList(row[key]); });
        return out;
    });
}

function parseStorylinesJson(parsed) {
    if (!Array.isArray(parsed) && !Array.isArray(parsed?.storylines)) {
        throw new Error('Expected a JSON array of storylines');
    }
    return normalizeStorylineRows(parsed);
}

export default function StorylinesEditor({ storylines, onChange, names = [], places = [] }) {
    const nextClientId = useRef(0);
    const [openId, setOpenId] = useState('');
    const [jsonMode, setJsonMode] = useState(false);
    const [jsonText, setJsonText] = useState('');
    const [jsonErr, setJsonErr] = useState('');
    const rows = storylines || [];

    const addRow = () => {
        nextClientId.current += 1;
        const _clientId = `new-storyline-${nextClientId.current}`;
        onChange([...rows, ...normalizeStorylineRows([{ _clientId }])]);
        setOpenId(_clientId);
    };
    const update = (i, patch) => onChange(rows.map((row, j) => (j === i ? { ...row, ...patch } : row)));
    const updateStage = (i, n, patch) => update(i, {
        stages: rows[i].stages.map((stage, k) => (k === n ? { ...stage, ...patch } : stage)),
    });
    const remove = (i) => onChange(rows.filter((_, j) => j !== i));

    const toggleJson = () => {
        if (!jsonMode) {
            setJsonText(jsonEditorValue(serializeStorylinesForSave(rows)));
            setJsonErr('');
        }
        setJsonMode(!jsonMode);
    };

    useDebouncedEffect(() => {
        if (!jsonMode || !jsonText.trim()) return;
        try {
            onChange(parseStorylinesJson(JSON.parse(jsonText)));
            setJsonErr('');
        } catch (e) {
            setJsonErr(e?.message || 'Invalid JSON');
        }
    }, [jsonMode, jsonText, onChange], 700);

    const area = (label, value, onText, placeholder, rowsShown = 2) => (
        <label className="et-studio-field">
            <span className="et-studio-field__l">{label}</span>
            <textarea
                className="et-studio-textarea"
                rows={rowsShown}
                value={value}
                onChange={(e) => onText(e.target.value)}
                placeholder={placeholder}
            />
        </label>
    );
    const days = (label, value, onText, placeholder, low) => (
        <label className="et-studio-field">
            <span className="et-studio-field__l">{label}</span>
            <input
                type="number"
                min={low}
                className="et-studio-input"
                value={value}
                onChange={(e) => onText(e.target.value)}
                placeholder={placeholder}
            />
        </label>
    );
    const tags = (row, i, field, label, suggestions, placeholder) => (
        <div className="et-studio-field">
            <span className="et-studio-field__l">{label}</span>
            <StudioTagsField
                value={row[field]}
                onChange={(value) => update(i, { [field]: value })}
                suggestions={suggestions}
                placeholder={placeholder}
            />
        </div>
    );

    const details = (row, i) => (
        <>
            <div className="et-studio-stack__pair">
                {tags(row, i, 'who', 'Who drives it', names, 'Add a character or faction…')}
                {tags(row, i, 'against', 'Who is against them', names, 'Add a character or faction…')}
            </div>
            {tags(row, i, 'places', 'Where it shows', places, 'Add a place…')}
            {STAGES.map(([stage, happens, signs], n) => (
                <div key={stage} className="et-studio-stack__pair">
                    {area(`${stage}: what happens`, row.stages[n].happens, (text) => updateStage(i, n, { happens: text }), happens)}
                    {area(`${stage}: what people notice`, row.stages[n].signs, (text) => updateStage(i, n, { signs: text }), signs)}
                </div>
            ))}
            {area(
                'How it could end without the player, one per line',
                row.endings,
                (text) => update(i, { endings: text }),
                'The Guild pays to get the road open.',
            )}
            <div className="et-studio-stack__pair">
                <label className="et-studio-field">
                    <span className="et-studio-field__l">It begins</span>
                    <select
                        className="et-studio-input"
                        value={row.byHand ? BY_HAND : 'auto'}
                        onChange={(e) => update(i, { byHand: e.target.value === BY_HAND })}
                    >
                        <option value="auto">By itself</option>
                        <option value={BY_HAND}>Only when the player starts it</option>
                    </select>
                </label>
                {row.byHand ? null : days('After how many story days', row.starts, (text) => update(i, { starts: text }), '0', 0)}
                {days('Story days between moves', row.days, (text) => update(i, { days: text }), 'From Settings', 1)}
            </div>
        </>
    );

    return (
        <StudioPanelGroup
            title="Storylines"
            mark="Optional"
            hint="Trouble that builds up with or without the player. Leave a stage empty and it is written during play. A chat keeps the version it began with, so changes here only reach chats that have not started it."
            defaultOpen={false}
            trail={rows.length ? String(rows.length) : null}
            actions={<JsonToggleButton active={jsonMode} onClick={toggleJson} title="Edit storylines.json" />}
        >
            {jsonMode ? (
                <JsonEditorPane
                    value={jsonText}
                    onChange={(e) => { setJsonText(e.target.value); setJsonErr(''); }}
                    error={jsonErr}
                    placeholder={WORLD_JSON_EXAMPLES.storylines}
                    rows={18}
                />
            ) : (
                <>
                    {rows.length === 0 ? (
                        <p className="et-studio-muted">None yet</p>
                    ) : (
                        <ul className="et-studio-stack">
                            {rows.map((row, i) => {
                                const open = openId === row._clientId;
                                return (
                                    <li key={row._clientId} className="et-studio-stack__item">
                                        <div className="et-studio-stack__fields">
                                            <label className="et-studio-field">
                                                <span className="et-studio-field__l">Title</span>
                                                <input
                                                    type="text"
                                                    className="et-studio-input"
                                                    value={row.title}
                                                    onChange={(e) => update(i, { title: e.target.value })}
                                                    placeholder="The unpaid convoy"
                                                />
                                            </label>
                                            {area(
                                                'What is behind it',
                                                row.about,
                                                (text) => update(i, { about: text }),
                                                'The company lost a convoy and the Guild will not pay. Only those who are part of it know this.',
                                                3,
                                            )}
                                            {open ? details(row, i) : null}
                                            <GhostButton
                                                type="button"
                                                className="et-studio-btn et-studio-btn--sm"
                                                aria-expanded={open}
                                                onClick={() => setOpenId(open ? '' : row._clientId)}
                                            >
                                                {open ? 'Show less' : 'Stages, people and pace'}
                                            </GhostButton>
                                        </div>
                                        <GhostButton
                                            type="button"
                                            className="et-icon-action et-icon-action--remove"
                                            onClick={() => remove(i)}
                                            title="Remove storyline"
                                            aria-label="Remove storyline"
                                        >
                                            <Icons.Trash aria-hidden />
                                        </GhostButton>
                                    </li>
                                );
                            })}
                        </ul>
                    )}

                    <GhostButton type="button" className="et-studio-btn et-studio-btn--sm" onClick={addRow}>
                        <Icons.Plus className="et-studio-chip__icon" aria-hidden />
                        Add storyline
                    </GhostButton>
                </>
            )}
        </StudioPanelGroup>
    );
}
