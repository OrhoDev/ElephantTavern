import { useEffect, useId, useState } from 'react';
import ModalCloseButton from '../ui/ModalCloseButton';
import { PROMPT_GUIDE_SECTIONS } from './promptGuideContent';
import '../../studio/guide/studioGuide.css';

export default function PromptGuidePanel({ open, onClose }) {
    const titleId = useId();
    const [activeId, setActiveId] = useState(PROMPT_GUIDE_SECTIONS[0]?.id || 'stack');

    useEffect(() => {
        if (!open) return undefined;
        const onKey = (event) => {
            if (event.key === 'Escape') onClose?.();
        };
        document.addEventListener('keydown', onKey);
        return () => document.removeEventListener('keydown', onKey);
    }, [open, onClose]);

    useEffect(() => {
        if (open) setActiveId(PROMPT_GUIDE_SECTIONS[0]?.id || 'stack');
    }, [open]);

    if (!open) return null;

    const section = PROMPT_GUIDE_SECTIONS.find((item) => item.id === activeId) || PROMPT_GUIDE_SECTIONS[0];

    return (
        <div className="et-studio-guide-overlay" role="dialog" aria-modal="true" aria-labelledby={titleId}>
            <button
                type="button"
                className="et-studio-guide-backdrop"
                onClick={onClose}
                aria-label="Close guide"
            />
            <div className="et-studio-guide-panel">
                <header className="et-studio-guide-head">
                    <h2 id={titleId} className="et-studio-guide-title">Prompt guide</h2>
                    <ModalCloseButton onClick={onClose} label="Close guide" />
                </header>
                <div className="et-studio-guide-body">
                    <nav className="et-studio-guide-nav" aria-label="Guide sections">
                        {PROMPT_GUIDE_SECTIONS.map((item) => (
                            <button
                                key={item.id}
                                type="button"
                                className={`et-studio-guide-nav__btn${item.id === section.id ? ' is-active' : ''}`}
                                onClick={() => setActiveId(item.id)}
                            >
                                {item.title}
                            </button>
                        ))}
                    </nav>
                    <article className="et-studio-guide-article">
                        <h3 className="et-studio-guide-article__title">{section.title}</h3>
                        {(section.paragraphs || []).map((paragraph) => (
                            <p key={paragraph} className="et-studio-guide-article__p">{paragraph}</p>
                        ))}
                        {Array.isArray(section.bullets) && section.bullets.length ? (
                            <ul className="et-studio-guide-article__list">
                                {section.bullets.map((bullet) => (
                                    <li key={bullet}>{bullet}</li>
                                ))}
                            </ul>
                        ) : null}
                    </article>
                </div>
            </div>
        </div>
    );
}
