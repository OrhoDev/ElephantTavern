import PrimaryButton from '../../components/ui/PrimaryButton';

export default function NarrativeSeed({ label, value, onChange, onRunAnalyst, analystBusy, runLabel = 'Run Analyst' }) {
    return (
        <div className="et-studio-seed">
            <label className="et-studio-label">{label}</label>
            <textarea
                className="et-studio-textarea et-studio-textarea--seed"
                value={value}
                onChange={(e) => onChange(e.target.value)}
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
