import { useState, useRef, useEffect } from 'react';
import GhostButton from './GhostButton';

/**
 * A custom select component that follows the studio's design system.
 * Replaces standard HTML <select> elements.
 */
export default function CustomSelect({ 
    value, 
    onChange, 
    options, 
    className = '', 
    placeholder = 'Select option...',
    upwards = false,
    disabled = false,
}) {
    const [open, setOpen] = useState(false);
    const wrapRef = useRef(null);

    useEffect(() => {
        const onDoc = (e) => {
            if (wrapRef.current && !wrapRef.current.contains(e.target)) setOpen(false);
        };
        document.addEventListener('mousedown', onDoc);
        return () => document.removeEventListener('mousedown', onDoc);
    }, []);

    const selectedOption = options.find(o => o.value === value);

    return (
        <div ref={wrapRef} className={`et-combobox ${className}`}>
            <button
                type="button"
                className={`et-studio-input et-studio-input--select ${open ? 'et-studio-input--open' : ''} ${open && upwards ? 'et-studio-input--open-up' : ''} ${disabled ? 'is-disabled' : ''}`}
                onClick={() => { if (!disabled) setOpen(!open); }}
                disabled={disabled}
            >
                {selectedOption ? (
                    <span className="et-combobox__value">{selectedOption.label}</span>
                ) : (
                    <span className="et-combobox__placeholder">{placeholder}</span>
                )}
                <span className={`et-select-arrow ${open ? 'et-select-arrow--open' : ''}`}>▼</span>
            </button>

            {open && (
                <ul className={`et-combobox__list ${upwards ? 'et-combobox__list--up' : ''}`}>
                    {options.map(o => (
                        <li key={o.value}>
                            <GhostButton
                                type="button"
                                className={`et-combobox__item ${o.value === value ? 'active' : ''}`}
                                onClick={() => {
                                    onChange(o.value);
                                    setOpen(false);
                                }}
                            >
                                {o.hint ? (
                                    <span className="et-combobox__item-stack">
                                        <span className="et-combobox__item-label">{o.label}</span>
                                        <span className="et-combobox__item-hint">{o.hint}</span>
                                    </span>
                                ) : (
                                    o.label
                                )}
                            </GhostButton>
                        </li>
                    ))}
                </ul>
            )}
        </div>
    );
}
