import { FieldLabel } from './StudioHint';

/** Free text, with the three usual ones offered. The narrator reads it from the card. */
export default function PronounsField({ value, onChange }) {
    return (
        <label className="et-studio-field">
            <FieldLabel>Pronouns</FieldLabel>
            <input
                type="text"
                className="et-studio-input"
                list="et-pronouns"
                placeholder="she/her, he/him, they/them…"
                maxLength={40}
                value={value || ''}
                onChange={(e) => onChange(e.target.value)}
            />
            <datalist id="et-pronouns">
                <option value="she/her" />
                <option value="he/him" />
                <option value="they/them" />
            </datalist>
            <span className="et-studio-field__hint">
                The narrator uses these. If this stays empty, it may guess.
            </span>
        </label>
    );
}
