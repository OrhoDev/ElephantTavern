import { useRef } from 'react';
import ForgeMenu from './ForgeMenu';
import GhostButton from '../ui/GhostButton';

function IconHome() {
    return (
        <svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden>
            <path d="M3 9.5L12 3l9 6.5V20a1 1 0 0 1-1 1h-5v-7H9v7H4a1 1 0 0 1-1-1V9.5z" strokeLinejoin="round" />
        </svg>
    );
}

function IconChat() {
    return (
        <svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden>
            <path d="M21 11.5a8.38 8.38 0 0 1-.9 3.8 8.5 8.5 0 0 1-7.6 4.7 8.38 8.38 0 0 1-3.8-.9L3 21l1.9-5.7a8.38 8.38 0 0 1-.9-3.8 7.5 7.5 0 0 1 .6-3 8.5 8.5 0 0 1 4.7-4.7 8.38 8.38 0 0 1 3.8-.9h.5a8.48 8.48 0 0 1 8 8v.5z" strokeLinejoin="round" />
        </svg>
    );
}

function IconStudio() {
    return (
        <svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden>
            <path d="M14.7 6.3a1 1 0 0 0 0 1.4l1.6 1.6a1 1 0 0 0 1.4 0l3.77-3.77a6 6 0 0 1-7.94 7.94l-6.91 6.91a2.12 2.12 0 0 1-3-3l6.91-6.91a6 6 0 0 1 7.94-7.94l-3.76 3.76z" strokeLinejoin="round" />
        </svg>
    );
}

function IconSettings() {
    return (
        <svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden>
            <circle cx="12" cy="12" r="3" />
            <path
                d="M12 1v2M12 21v2M4.22 4.22l1.42 1.42M18.36 18.36l1.42 1.42M1 12h2M21 12h2M4.22 19.78l1.42-1.42M18.36 5.64l1.42-1.42"
                strokeLinecap="round"
            />
        </svg>
    );
}

export default function GlobalNavbar({
    activeView,
    onNavigate,
    isForgeMenuOpen,
    onForgeMenuToggle,
    onForgePick,
    canOpenChat = true,
}) {
    const forgeAnchorRef = useRef(null);

    return (
        <header className="et-global-nav" role="banner">
            <nav className="et-global-nav__inner" aria-label="Main">
                <div className="et-global-nav__tabs">
                    <GhostButton
                        type="button"
                        className={`et-global-nav__tab ${activeView === 'HOME' ? 'et-global-nav__tab--active' : ''}`}
                        aria-label="Home"
                        aria-current={activeView === 'HOME' ? 'page' : undefined}
                        onClick={() => onNavigate('HOME')}
                    >
                        <IconHome />
                    </GhostButton>
                    <GhostButton
                        type="button"
                        className={`et-global-nav__tab ${activeView === 'CHAT' ? 'et-global-nav__tab--active' : ''} ${!canOpenChat ? 'et-global-nav__tab--disabled' : ''}`}
                        aria-label="Chat"
                        disabled={!canOpenChat}
                        aria-current={activeView === 'CHAT' ? 'page' : undefined}
                        onClick={() => canOpenChat && onNavigate('CHAT')}
                    >
                        <IconChat />
                    </GhostButton>

                    <div className="et-global-nav__forge-wrap">
                        <GhostButton
                            ref={forgeAnchorRef}
                            type="button"
                            className={`et-global-nav__forge ${isForgeMenuOpen ? 'et-global-nav__forge--open' : ''}`}
                            aria-label="Forge menu"
                            aria-expanded={isForgeMenuOpen}
                            aria-haspopup="menu"
                            onClick={() => onForgeMenuToggle()}
                        >
                            <svg 
                                width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5" aria-hidden
                                style={{ transform: isForgeMenuOpen ? 'rotate(45deg)' : 'rotate(0deg)', transition: 'transform 0.3s cubic-bezier(0.16, 1, 0.3, 1)' }}
                            >
                                <path d="M12 5v14M5 12h14" strokeLinecap="round" />
                            </svg>
                        </GhostButton>
                        <ForgeMenu
                            open={isForgeMenuOpen}
                            anchorRef={forgeAnchorRef}
                            onClose={() => onForgeMenuToggle(false)}
                            onPick={(creationType) => {
                                onForgePick(creationType);
                            }}
                        />
                    </div>

                    <GhostButton
                        type="button"
                        className={`et-global-nav__tab ${activeView === 'STUDIO' ? 'et-global-nav__tab--active' : ''}`}
                        aria-label="Studio"
                        aria-current={activeView === 'STUDIO' ? 'page' : undefined}
                        onClick={() => onNavigate('STUDIO')}
                    >
                        <IconStudio />
                    </GhostButton>
                    <GhostButton
                        type="button"
                        className={`et-global-nav__tab ${activeView === 'SETTINGS' ? 'et-global-nav__tab--active' : ''}`}
                        aria-label="Settings"
                        aria-current={activeView === 'SETTINGS' ? 'page' : undefined}
                        onClick={() => onNavigate('SETTINGS')}
                    >
                        <IconSettings />
                    </GhostButton>
                </div>
            </nav>
        </header>
    );
}
