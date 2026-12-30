import { useState } from 'react';
import { promptGauge, shortCount } from '../../utils/promptGauge';

/** A thin bar under the message box: how full the last prompt was, and with what. */
export default function PromptGauge({ budget }) {
    const [open, setOpen] = useState(false);
    const gauge = promptGauge(budget);
    if (!gauge) return null;
    return (
        <div className="et-gauge">
            <button
                type="button"
                className="et-gauge__bar"
                aria-expanded={open}
                aria-label={`Prompt ${gauge.percent}% full. Show what is in it.`}
                onClick={() => setOpen(!open)}
            >
                <span className="et-gauge__track"><span className="et-gauge__fill" style={{ width: `${gauge.percent}%` }} /></span>
                <span className="et-gauge__label">
                    Prompt {gauge.percent}%, about {shortCount(gauge.tokens)} of {shortCount(gauge.room)} tokens
                </span>
            </button>
            {open ? (
                <div className="et-gauge__more">
                    <ul>
                        {gauge.parts.map((part) => (
                            <li key={part.key}><span>{part.label}</span><span>{shortCount(part.tokens)} ({part.percent}%)</span></li>
                        ))}
                    </ul>
                    <p>
                        {gauge.trimmed
                            ? 'Older scenes no longer fit word for word. What happened in them still comes back as memories.'
                            : 'Everything fits. When it no longer does, the oldest scenes come back as memories instead.'}
                        {' '}The size is set in Settings, Models, Context.
                    </p>
                </div>
            ) : null}
        </div>
    );
}
