import { useCallback, useEffect, useRef } from 'react';
import { PaperPlaneTilt } from '@phosphor-icons/react';
import GhostButton from '../ui/GhostButton';
import PrimaryButton from '../ui/PrimaryButton';
import PlayTurnStatus from './PlayTurnStatus';
import { usePlayPreferences } from '../../context/PlayPreferencesProvider';
import { proseInputPlaceholder } from '../../utils/proseMarkers';

const MIN_ROWS = 2;
const MAX_ROWS = 16;

export default function PlayInputZone({
    input,
    loading,
    playTurnProof,
    slash,
    onSubmit,
    analystStrict = false,
    analystPending = false,
    godPaused = false,
}) {
    const { proseMarkers } = usePlayPreferences();
    const textareaRef = useRef(null);
    const {
        commandMenuRef,
        paramMenuRef,
        isFullSlashHelp,
        slashMenuCommands,
        showSlashCommandMenu,
        showParamSuggestions,
        parameterSuggestions,
        selectedCommandIndex,
        selectedParamIndex,
        handleInputChange,
        handleInputKeyDown,
        selectCommand,
        selectParameter,
    } = slash;

    const syncTextareaHeight = useCallback(() => {
        const el = textareaRef.current;
        if (!el) return;
        el.style.height = 'auto';
        const style = window.getComputedStyle(el);
        const lineHeight = parseFloat(style.lineHeight) || 22;
        const padding = parseFloat(style.paddingTop) + parseFloat(style.paddingBottom);
        const minH = lineHeight * MIN_ROWS + padding;
        const maxH = lineHeight * MAX_ROWS + padding;
        const next = Math.min(Math.max(el.scrollHeight, minH), maxH);
        el.style.height = `${next}px`;
        el.style.overflowY = el.scrollHeight > maxH ? 'auto' : 'hidden';
    }, []);

    useEffect(() => {
        syncTextareaHeight();
    }, [input, syncTextareaHeight]);

    return (
        <div className="input-zone" data-et-tour="play-input">
            <PlayTurnStatus proof={playTurnProof} pending={analystPending && !loading} />
            {godPaused ? (
                <p className="play-turn-status" role="status">Paused</p>
            ) : null}
            {loading && analystStrict ? (
                <p className="play-turn-status" role="status">Saving what happened…</p>
            ) : null}
            {showSlashCommandMenu && (
                <div ref={commandMenuRef} className="et-slash-menu">
                    <ul className="et-combobox__list et-combobox__list--up" role="listbox" aria-label="Slash commands">
                        {slashMenuCommands.map((cmd, i) => (
                            <li key={cmd.command} role="option" aria-selected={i === selectedCommandIndex}>
                                <GhostButton
                                    type="button"
                                    data-ac-index={i}
                                    className={`et-combobox__item et-slash-menu__item ${i === selectedCommandIndex ? 'active' : ''}`}
                                    onClick={() => selectCommand(cmd.command)}
                                >
                                    <code className="et-slash-menu__cmd">{cmd.command}</code>
                                    <span className="et-slash-menu__desc">{cmd.description}</span>
                                    {isFullSlashHelp && cmd.syntax ? (
                                        <span className="et-slash-menu__syntax">{cmd.syntax}</span>
                                    ) : null}
                                </GhostButton>
                            </li>
                        ))}
                    </ul>
                </div>
            )}
            {input.startsWith('/') && showParamSuggestions && parameterSuggestions.length > 0 && (
                <div ref={paramMenuRef} className="et-slash-menu">
                    <ul className="et-combobox__list et-combobox__list--up" role="listbox" aria-label="Command parameters">
                        {parameterSuggestions.map((param, i) => (
                            <li key={param} role="option" aria-selected={i === selectedParamIndex}>
                                <GhostButton
                                    type="button"
                                    data-ac-index={i}
                                    className={`et-combobox__item et-slash-menu__item ${i === selectedParamIndex ? 'active' : ''}`}
                                    onClick={() => selectParameter(param)}
                                >
                                    <code className="et-slash-menu__cmd">{param}</code>
                                    {input.trim().split(' ')[0] === '/spawn' && (
                                        <span className="et-slash-menu__tag">Character</span>
                                    )}
                                    {(['/damage', '/heal', '/remove', '/dead'].includes(input.trim().split(' ')[0])) && (
                                        <span className="et-slash-menu__tag">Target</span>
                                    )}
                                    {input.trim().split(' ')[0] === '/condition' && (
                                        <span className="et-slash-menu__tag">Status effect</span>
                                    )}
                                </GhostButton>
                            </li>
                        ))}
                    </ul>
                </div>
            )}
            <form className="input-form glass specular-edge" onSubmit={onSubmit}>
                <textarea
                    ref={textareaRef}
                    value={input}
                    onChange={(e) => {
                        handleInputChange(e);
                        requestAnimationFrame(syncTextareaHeight);
                    }}
                    onKeyDown={(e) => handleInputKeyDown(e, { loading })}
                    placeholder={
                        input.startsWith('/')
                            ? 'Slash command…'
                            : proseInputPlaceholder(proseMarkers)
                    }
                    disabled={loading || godPaused}
                    autoFocus
                    autoComplete="off"
                    rows={MIN_ROWS}
                    className="input-field input-field--grow"
                    onFocus={(e) => {
                        try {
                            e.target.scrollIntoView({ block: 'nearest', inline: 'nearest' });
                        } catch {
                            /* ignore */
                        }
                    }}
                />
                <PrimaryButton
                    className="play-input-send"
                    type="submit"
                    disabled={loading || godPaused}
                    aria-label={godPaused ? 'Paused' : loading ? 'Sending…' : 'Send message'}
                    title={godPaused ? 'Paused' : loading ? 'Sending…' : 'Send'}
                >
                    <PaperPlaneTilt size={20} weight="bold" aria-hidden />
                </PrimaryButton>
            </form>
        </div>
    );
}
