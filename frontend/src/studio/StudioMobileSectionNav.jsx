import GhostButton from '../components/ui/GhostButton';

/**
 * One-section-per-screen Studio create on phone.
 * @param {{ sections: { id: string, label: string }[], onSelect: (id: string) => void }} props
 */
export default function StudioMobileSectionNav({ sections, onSelect }) {
    return (
        <nav className="et-studio-mobile-sections" aria-label="Character sections">
            <ul className="et-studio-mobile-sections__list">
                {sections.map((s) => (
                    <li key={s.id}>
                        <GhostButton
                            type="button"
                            className="et-studio-mobile-sections__row"
                            onClick={() => onSelect(s.id)}
                        >
                            <span>{s.label}</span>
                        </GhostButton>
                    </li>
                ))}
            </ul>
        </nav>
    );
}
