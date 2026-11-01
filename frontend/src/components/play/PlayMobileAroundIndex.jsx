import { MagnifyingGlass, Question } from '@phosphor-icons/react';
import GhostButton from '../ui/GhostButton';
import { PLAY_AROUND_SECTIONS } from './playAroundSections';

export default function PlayMobileAroundIndex({ onPick, highlights = null }) {
    return (
        <nav className="play-around-index" aria-label="Around this chat">
            <ul className="play-around-index__list">
                {PLAY_AROUND_SECTIONS.map((entry) => {
                    const highlight =
                        entry.id === 'logs' && highlights?.diagnostics
                        || entry.id === 'cast' && highlights?.cast;
                    const Icon = entry.action === 'find' ? MagnifyingGlass : entry.action === 'help' ? Question : null;
                    return (
                        <li key={entry.id}>
                            <GhostButton
                                type="button"
                                className={`play-around-index__row${highlight ? ' is-highlighted' : ''}`}
                                onClick={() => onPick(entry)}
                            >
                                {Icon ? <Icon size={22} weight="bold" aria-hidden className="play-around-index__icon" /> : null}
                                <span className="play-around-index__label">{entry.label}</span>
                            </GhostButton>
                        </li>
                    );
                })}
            </ul>
        </nav>
    );
}
