import GhostButton from '../../components/ui/GhostButton';

export default function JsonPageToggle({ open, onToggle, title = 'Edit as JSON' }) {
    return (
        <GhostButton
            type="button"
            className={`et-studio-btn et-studio-btn--sm et-studio-json-toggle ${open ? 'active' : ''}`}
            onClick={onToggle}
            title={open ? 'Back to list' : title}
            aria-expanded={open}
        >
            {open ? 'List' : 'JSON'}
        </GhostButton>
    );
}
