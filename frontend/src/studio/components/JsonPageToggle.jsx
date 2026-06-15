import GhostButton from '../../components/ui/GhostButton';
import { STUDIO_TOOLBAR_BTN_CLASS } from '../utils/studioToolbarButton';

export default function JsonPageToggle({ open, onToggle, title = 'Edit as JSON' }) {
    return (
        <GhostButton
            type="button"
            className={STUDIO_TOOLBAR_BTN_CLASS}
            onClick={onToggle}
            title={open ? 'Back to list' : title}
            aria-expanded={open}
        >
            {open ? 'List' : 'JSON'}
        </GhostButton>
    );
}
