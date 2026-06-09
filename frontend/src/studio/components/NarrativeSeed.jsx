import PrimaryButton from '../../components/ui/PrimaryButton';

export default function NarrativeSeed({ label, value, onChange, onRunAnalyst, analystBusy, runLabel = 'Run Analyst', placeholder }) {
    const defaultPlaceholder =
        'Paste lore, backstory, wiki text, or any raw material here.\n\n' +
        'The Analyst reads this and fills the fields below. ' +
        'personality, speech style, background, relationships, etc.\n\n' +
        'The more detail you provide, the richer the output.';

    return (
        <div className="et-studio-seed">
            <label className="et-studio-label">{label}</label>
            <textarea
                className="et-studio-textarea et-studio-textarea--seed"
                value={value}
                onChange={(e) => onChange(e.target.value)}
                placeholder={placeholder || defaultPlaceholder}
                rows={18}
                spellCheck
            />
            <PrimaryButton
                type="button"
                className="et-studio-btn et-studio-btn--primary"
                disabled={analystBusy}
                onClick={onRunAnalyst}
            >
                {analystBusy ? 'Analyst running…' : runLabel}
            </PrimaryButton>
        </div>
    );
}
