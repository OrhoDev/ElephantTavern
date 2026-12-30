import { useEffect, useState } from 'react';
import GhostButton from '../ui/GhostButton';

function NumberKnob({ knob, onChange }) {
    const [text, setText] = useState(String(knob.value));
    useEffect(() => { setText(String(knob.value)); }, [knob.value]);
    const commit = (raw) => {
        const value = Number(raw);
        if (raw === '' || !Number.isFinite(value)) setText(String(knob.value));
        else if (value !== knob.value) onChange(value);
    };
    return (
        <span className="et-knob__number">
            <input
                type="range"
                min={knob.low}
                max={knob.high}
                step={knob.step}
                value={Number(text) || 0}
                aria-label={knob.label}
                onChange={(e) => setText(e.target.value)}
                onPointerUp={(e) => commit(e.target.value)}
                onKeyUp={(e) => commit(e.target.value)}
                onBlur={(e) => commit(e.target.value)}
            />
            <input
                type="number"
                className="et-ms-input"
                min={knob.low}
                max={knob.high}
                step={knob.step}
                value={text}
                aria-label={`${knob.label}, number`}
                onChange={(e) => setText(e.target.value)}
                onBlur={(e) => commit(e.target.value)}
                onKeyDown={(e) => { if (e.key === 'Enter') commit(e.target.value); }}
            />
        </span>
    );
}

/** The numbers and switches of one group. `onChange(id, value)`; null goes back to the shipped value. */
export default function KnobFields({ knobs, onChange }) {
    return (
        <div className="et-knobs">
            {knobs.map((knob) => (
                <div key={knob.id} className="et-knob">
                    <div className="et-knob__text">
                        <strong>{knob.label}</strong>
                        <span>{knob.help}</span>
                    </div>
                    <div className="et-knob__control">
                        {knob.switch ? (
                            <label className="et-knob__switch">
                                <input
                                    type="checkbox"
                                    checked={knob.value}
                                    aria-label={knob.label}
                                    onChange={(e) => onChange(knob.id, e.target.checked)}
                                />
                                {knob.value ? 'On' : 'Off'}
                            </label>
                        ) : <NumberKnob knob={knob} onChange={(value) => onChange(knob.id, value)} />}
                        {knob.customized ? (
                            <GhostButton type="button" className="et-btn--sm" onClick={() => onChange(knob.id, null)}>
                                Back to {knob.switch ? (knob.default ? 'on' : 'off') : knob.default}
                            </GhostButton>
                        ) : null}
                    </div>
                </div>
            ))}
        </div>
    );
}
