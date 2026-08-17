import { useRef } from 'react';
import { Chat, House, PenNib, GearSix, Question } from '@phosphor-icons/react';
import ForgeMenu from './ForgeMenu';
import GhostButton from '../ui/GhostButton';

const NAV_TAB_ICON = 24;
const HELP_ICON = 24;

export default function GlobalNavbar({
    activeView,
    onNavigate,
    isForgeMenuOpen,
    onForgeMenuToggle,
    onForgePick,
    canOpenChat = true,
    onHelp = null,
    helpLabel = 'Help',
}) {
    const forgeAnchorRef = useRef(null);
    const showHelp = typeof onHelp === 'function';

    return (
        <header className="et-global-nav" role="banner">
            <nav className="et-global-nav__inner" aria-label="Main">
                <div className="et-global-nav__tabs">
                    <GhostButton
                        type="button"
                        className={`et-global-nav__tab ${activeView === 'HOME' ? 'et-global-nav__tab--active' : ''}`}
                        aria-label="Home"
                        aria-current={activeView === 'HOME' ? 'page' : undefined}
                        data-et-tour="nav-home"
                        onClick={() => onNavigate('HOME')}
                    >
                        <House size={NAV_TAB_ICON} aria-hidden />
                        <span className="et-global-nav__tab-label">Home</span>
                    </GhostButton>
                    <GhostButton
                        type="button"
                        className={`et-global-nav__tab ${activeView === 'CHAT' ? 'et-global-nav__tab--active' : ''} ${!canOpenChat ? 'et-global-nav__tab--disabled' : ''}`}
                        aria-label="Chat"
                        disabled={!canOpenChat}
                        aria-current={activeView === 'CHAT' ? 'page' : undefined}
                        data-et-tour="nav-chat"
                        onClick={() => canOpenChat && onNavigate('CHAT')}
                    >
                        <Chat size={NAV_TAB_ICON} aria-hidden />
                        <span className="et-global-nav__tab-label">Chat</span>
                    </GhostButton>

                    <div className="et-global-nav__forge-wrap" data-et-tour="nav-forge">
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
                                width="24"
                                height="24"
                                viewBox="0 0 24 24"
                                fill="none"
                                stroke="currentColor"
                                strokeWidth="2.5"
                                aria-hidden
                                style={{
                                    transform: isForgeMenuOpen ? 'rotate(45deg)' : 'rotate(0deg)',
                                    transition: 'transform 0.3s cubic-bezier(0.16, 1, 0.3, 1)',
                                }}
                            >
                                <path d="M12 5v14M5 12h14" strokeLinecap="round" />
                            </svg>
                            <span className="et-global-nav__tab-label">Create</span>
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
                        data-et-tour="nav-studio"
                        onClick={() => onNavigate('STUDIO')}
                    >
                        <PenNib size={NAV_TAB_ICON} aria-hidden />
                        <span className="et-global-nav__tab-label">Studio</span>
                    </GhostButton>
                    <GhostButton
                        type="button"
                        className={`et-global-nav__tab ${activeView === 'SETTINGS' ? 'et-global-nav__tab--active' : ''}`}
                        aria-label="Settings"
                        aria-current={activeView === 'SETTINGS' ? 'page' : undefined}
                        data-et-tour="nav-settings"
                        onClick={() => onNavigate('SETTINGS')}
                    >
                        <GearSix size={NAV_TAB_ICON} aria-hidden />
                        <span className="et-global-nav__tab-label">Settings</span>
                    </GhostButton>
                </div>
            </nav>
            {showHelp ? (
                <GhostButton
                    type="button"
                    className="et-global-nav__help"
                    aria-label={helpLabel}
                    title={helpLabel}
                    onClick={onHelp}
                >
                    <Question size={HELP_ICON} aria-hidden />
                </GhostButton>
            ) : null}
        </header>
    );
}
