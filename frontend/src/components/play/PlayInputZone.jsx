import { useCallback, useEffect, useLayoutEffect, useRef } from 'react';
import { MagicWand, PaperPlaneTilt, Square } from '@phosphor-icons/react';
import GhostButton from '../ui/GhostButton';
import PrimaryButton from '../ui/PrimaryButton';
import PlayTurnStatus from './PlayTurnStatus';
import PlayCursorQuota from './PlayCursorQuota';
import { usePlayPreferences } from '../../context/PlayPreferencesProvider';
import { useNarrowLayout } from '../../hooks/useNarrowLayout';
import { proseInputPlaceholder } from '../../utils/proseMarkers';

const MIN_ROWS = 2;
const MAX_ROWS = 5;
const MAX_ROWS_NARROW = 4;

export default function PlayInputZone({
    input,
    loading,
    generating = false,
    suggesting = false,
    playTurnProof,
    slash,
    onSubmit,
    onStop,
    onSuggest,
    onStopSuggest,
    analystStrict = false,
    analystPending = false,
    godPaused = false,
    backendReady = true,
    onNeedBackend,
}) {
    const { proseMarkers } = usePlayPreferences();
    const narrow = useNarrowLayout();
    const textareaRef = useRef(null);
    const minRows = narrow ? 1 : MIN_ROWS;
    const maxRows = narrow ? MAX_ROWS_NARROW : MAX_ROWS;
    const {
        commandMenuRef,
        paramMenuRef,
        composerFocusRef,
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

    useEffect(() => {
        if (!composerFocusRef) return undefined;
        composerFocusRef.current = () => {
            const el = textareaRef.current;
            if (el && typeof el.focus === 'function') el.focus({ preventScroll: true });
        };
        return () => {
            if (composerFocusRef.current) composerFocusRef.current = null;
        };
    }, [composerFocusRef]);

    const syncTextareaHeight = useCallback(() => {
        const el = textareaRef.current;
        if (!el) return;
        // Measure intrinsic content height, not the flex-stretched box.
        const prevAlign = el.style.alignSelf;
        el.style.alignSelf = 'auto';
        el.style.height = 'auto';
        el.style.overflowY = 'hidden';
        const style = window.getComputedStyle(el);
        const lineHeight = parseFloat(style.lineHeight) || 22;
        const padding = parseFloat(style.paddingTop) + parseFloat(style.paddingBottom);
        const minH = lineHeight * minRows + padding;
        const maxH = lineHeight * maxRows + padding;
        const contentH = el.scrollHeight;
        const next = Math.min(Math.max(contentH, minH), maxH);
        el.style.height = `${next}px`;
        el.style.overflowY = contentH > maxH + 1 ? 'auto' : 'hidden';
        el.style.alignSelf = prevAlign;
    }, [minRows, maxRows]);

    useEffect(() => {
        syncTextareaHeight();
    }, [input, syncTextareaHeight]);

    useLayoutEffect(() => {
        const form = textareaRef.current?.closest('.input-form');
        if (!form) return;
        const busy = loading || generating;
        if (busy) {
            if (!form.dataset.etFrozenMinH) {
                syncTextareaHeight();
                const h = form.offsetHeight;
                form.dataset.etFrozenMinH = String(h);
                form.style.minHeight = `${h}px`;
            }
        } else {
            delete form.dataset.etFrozenMinH;
            form.style.minHeight = '';
            syncTextareaHeight();
        }
    }, [loading, generating, input, syncTextareaHeight]);

    // Phones must not raise the keyboard just because Chat mounted.
    useEffect(() => {
        if (!narrow) return undefined;
        const el = textareaRef.current;
        if (el && document.activeElement === el) el.blur();
        return undefined;
    }, [narrow]);

    return (
        <div className="input-zone" data-et-tour="play-input">
            <PlayTurnStatus proof={playTurnProof} pending={analystPending && !loading} />
            <PlayCursorQuota />
            {godPaused ? (
                <p className="play-turn-status" role="status">Paused</p>
            ) : null}
            {!backendReady ? (
                <div className="play-turn-status" role="status">
                    <span>Add a key or start Ollama before you chat.</span>
                    {' '}
                    <GhostButton type="button" onClick={() => onNeedBackend?.()}>
                        Set up
                    </GhostButton>
                </div>
            ) : null}
            {suggesting ? (
                <p className="play-turn-status" role="status">Suggesting a line…</p>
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
                                    onMouseDown={(e) => e.preventDefault()}
                                    onClick={(e) => {
                                        e.preventDefault();
                                        e.stopPropagation();
                                        selectCommand(cmd.command);
                                    }}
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
                        {parameterSuggestions.map((param, i) => {
                            const value = typeof param === 'string' ? param : param.value;
                            const label = typeof param === 'string' ? param : (param.label || param.value);
                            const tag = typeof param === 'string' ? '' : (param.tag || '');
                            return (
                                <li key={`${value}-${i}`} role="option" aria-selected={i === selectedParamIndex}>
                                    <GhostButton
                                        type="button"
                                        data-ac-index={i}
                                        className={`et-combobox__item et-slash-menu__item ${i === selectedParamIndex ? 'active' : ''}`}
                                        onMouseDown={(e) => e.preventDefault()}
                                        onClick={(e) => {
                                            e.preventDefault();
                                            e.stopPropagation();
                                            selectParameter(param);
                                        }}
                                    >
                                        <code className="et-slash-menu__cmd">{label}</code>
                                        {tag ? (
                                            <span className="et-slash-menu__tag">{tag}</span>
                                        ) : null}
                                    </GhostButton>
                                </li>
                            );
                        })}
                    </ul>
                </div>
            )}
            <form
                className="input-form glass specular-edge"
                onSubmit={(e) => {
                    if (generating) {
                        e.preventDefault();
                        onStop?.();
                        return;
                    }
                    if (!backendReady) {
                        e.preventDefault();
                        onNeedBackend?.();
                        return;
                    }
                    onSubmit(e);
                }}
            >
                <textarea
                    ref={textareaRef}
                    value={input}
                    onChange={(e) => {
                        handleInputChange(e);
                        requestAnimationFrame(syncTextareaHeight);
                    }}
                    onKeyDown={(e) => handleInputKeyDown(e, { loading })}
                    placeholder={
                        !backendReady
                            ? 'Add a key or start Ollama…'
                            : input.startsWith('/')
                            ? 'Slash command…'
                            : proseInputPlaceholder(proseMarkers)
                    }
                    disabled={loading || godPaused || !backendReady || suggesting}
                    autoFocus={!narrow}
                    autoComplete="off"
                    autoCapitalize="sentences"
                    autoCorrect="on"
                    spellCheck
                    inputMode="text"
                    enterKeyHint="send"
                    rows={minRows}
                    className="input-field input-field--grow"
                    onFocus={(e) => {
                        if (narrow) return;
                        try {
                            e.target.scrollIntoView({ block: 'nearest', inline: 'nearest' });
                        } catch {
                            /* ignore */
                        }
                    }}
                />
                <GhostButton
                    className={`play-input-suggest${suggesting ? ' play-input-suggest--busy' : ''}`}
                    type="button"
                    disabled={godPaused || !backendReady || loading || generating}
                    onClick={() => {
                        if (suggesting) onStopSuggest?.();
                        else onSuggest?.();
                    }}
                    aria-label={
                        suggesting
                            ? 'Stop suggestion'
                            : 'Suggest a reply'
                    }
                    title={suggesting ? 'Stop' : 'Suggest'}
                >
                    {suggesting
                        ? <Square size={14} weight="fill" aria-hidden />
                        : <MagicWand size={18} weight="bold" aria-hidden />}
                </GhostButton>
                <PrimaryButton
                    className={`play-input-send${generating ? ' play-input-send--stop' : ''}`}
                    type={generating ? 'button' : 'submit'}
                    disabled={godPaused || !backendReady || (loading && !generating)}
                    onMouseDown={(e) => {
                        if (!generating) e.preventDefault();
                    }}
                    onClick={generating ? (e) => {
                        e.preventDefault();
                        onStop?.();
                    } : undefined}
                    aria-label={
                        godPaused
                            ? 'Paused'
                            : generating
                            ? 'Stop generating'
                            : loading
                            ? 'Sending…'
                            : 'Send message'
                    }
                    title={
                        godPaused
                            ? 'Paused'
                            : generating
                            ? 'Stop'
                            : loading
                            ? 'Sending…'
                            : 'Send'
                    }
                >
                    {generating
                        ? <Square size={14} weight="fill" aria-hidden />
                        : <PaperPlaneTilt size={20} weight="bold" aria-hidden />}
                </PrimaryButton>
            </form>
        </div>
    );
}
