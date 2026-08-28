import { useEffect, useId, useState } from 'react';
import GhostButton from '../../components/ui/GhostButton';
import PrimaryButton from '../../components/ui/PrimaryButton';
import { Icons } from '../../components/ui/Icons';
import { STUDIO_GUIDE_SECTIONS } from './studioGuideContent';
import './studioGuide.css';

export default function StudioGuidePanel({ open, onClose, onStartTour }) {
    const titleId = useId();
    const [activeId, setActiveId] = useState(STUDIO_GUIDE_SECTIONS[0]?.id || 'overview');

    useEffect(() => {
        if (!open) return undefined;
        const onKey = (e) => {
            if (e.key === 'Escape') onClose?.();
        };
        document.addEventListener('keydown', onKey);
        return () => document.removeEventListener('keydown', onKey);
    }, [open, onClose]);

    useEffect(() => {
        if (open) setActiveId(STUDIO_GUIDE_SECTIONS[0]?.id || 'overview');
    }, [open]);

    if (!open) return null;

    const section = STUDIO_GUIDE_SECTIONS.find((s) => s.id === activeId) || STUDIO_GUIDE_SECTIONS[0];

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
                    <div>
                        <h2 id={titleId} className="et-studio-guide-title">Studio guide</h2>
                        <p className="et-studio-guide-lead">
                            How characters, worlds, and library entries work in this app.
                        </p>
                    </div>
                    <div className="et-studio-guide-head-actions">
                        {typeof onStartTour === 'function' ? (
                            <PrimaryButton
                                type="button"
                                className="et-studio-btn et-studio-btn--sm"
                                onClick={() => {
                                    onClose?.();
                                    onStartTour();
                                }}
                            >
                                Show tour
                            </PrimaryButton>
                        ) : null}
                        <GhostButton
                            type="button"
                            className="et-icon-action"
                            onClick={onClose}
                            title="Close"
                            aria-label="Close guide"
                        >
                            <Icons.X aria-hidden />
                        </GhostButton>
                    </div>
                </header>

                <div className="et-studio-guide-body">
                    <nav className="et-studio-guide-nav" aria-label="Guide sections">
                        {STUDIO_GUIDE_SECTIONS.map((s) => (
                            <button
                                key={s.id}
                                type="button"
                                className={`et-studio-guide-nav__btn${s.id === section.id ? ' is-active' : ''}`}
                                onClick={() => setActiveId(s.id)}
                            >
                                {s.title}
                            </button>
                        ))}
                    </nav>
                    <article className="et-studio-guide-article">
                        <h3 className="et-studio-guide-article__title">{section.title}</h3>
                        {(section.paragraphs || []).map((p, i) => (
                            <p key={i} className="et-studio-guide-article__p">{p}</p>
                        ))}
                        {Array.isArray(section.bullets) && section.bullets.length ? (
                            <ul className="et-studio-guide-article__list">
                                {section.bullets.map((b, i) => (
                                    <li key={i}>{b}</li>
                                ))}
                            </ul>
                        ) : null}
                    </article>
                </div>
            </div>
        </div>
    );
}
