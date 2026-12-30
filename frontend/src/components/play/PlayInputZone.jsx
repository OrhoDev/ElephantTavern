import { useCallback, useEffect, useLayoutEffect, useRef } from 'react';
import { CaretDown, CaretUp, ChatCircleDots, MagicWand, MagnifyingGlass, PaperPlaneTilt, Square, X } from '@phosphor-icons/react';
import GhostButton from '../ui/GhostButton';
import PrimaryButton from '../ui/PrimaryButton';
import PlayTurnStatus from './PlayTurnStatus';
import TurnStateReceipt from './TurnStateReceipt';
import { usePlayPreferences } from '../../context/PlayPreferencesProvider';
import { useNarrowLayout } from '../../hooks/useNarrowLayout';
import { applyAutoPairKeyDown } from '../../utils/autoPairMarkers';
import { proseInputPlaceholder } from '../../utils/proseMarkers';
import { parseUserInputSegments } from '../../utils/userInputSegments';

function suggestionBeats(line, markers) {
    const segments = parseUserInputSegments(line, markers);
    const beats = segments.filter((seg) => String(seg?.text || '').trim());
    if (!beats.length) return [{ type: 'narration', text: String(line || '') }];
    return beats;
}

function suggestionBeatText(seg) {
    let text = String(seg?.text || '').trim().replace(/^\*+|\*+$/g, '').trim();
    const wrapped = text.match(/^['"\u201c\u2018]([\s\S]*)['"\u201d\u2019]$/);
    if (wrapped) text = wrapped[1].trim();
    if (seg?.type === 'dialogue') return `\u201c${text}\u201d`;
    return text;
}

const MIN_ROWS = 2;
const MAX_ROWS = 5;
const MAX_ROWS_NARROW = 2;

export default function PlayInputZone({
    input,
    loading,
    generating = false,
    suggesting = false,
    playTurnProof,
    latestTurn = null,
    slash,
    onSubmit,
    onStop,
    onSuggest,
    onStopSuggest,
    analystStrict = false,
    analystPending = false,
    onStateReverted = null,
    godPaused = false,
    backendReady = true,
    onNeedBackend,
    findOpen = false,
    findQuery = '',
    findCount = 0,
    findIndex = 0,
    onFindOpen,
    onFindQuery,
    onFindStep,
    onFindClose,
    storyChoicesEnabled = false,
    storyChoices = [],
    choicesBusy = false,
    onChooseStoryChoice = null,
    onRefreshStoryChoices = null,
    askOpen = false,
    onAskToggle = null,
}) {
    const { proseMarkers } = usePlayPreferences();
    const narrow = useNarrowLayout();
    const textareaRef = useRef(null);
    const findInputRef = useRef(null);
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

    useEffect(() => {
        const onKey = (event) => {
            if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 'f') {
                event.preventDefault();
                onFindOpen?.();
            }
        };
        window.addEventListener('keydown', onKey);
        return () => window.removeEventListener('keydown', onKey);
    }, [onFindOpen]);

    useEffect(() => {
        if (findOpen) findInputRef.current?.focus();
    }, [findOpen]);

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

    const showSheetReceipt = Boolean(
        latestTurn
        && !latestTurn.isError
        && !String(latestTurn.providerError || '').trim()
        && !latestTurn?._pending
        && !latestTurn?.diagnostics?.command_mode,
    );

    return (
        <div className="input-zone" data-et-tour="play-input">
            {showSheetReceipt ? (
                <TurnStateReceipt
                    turn={latestTurn}
                    isLatestTurn
                    compact
                    busy={!!loading || !!generating}
                    analystPending={analystPending}
                    onStateReverted={onStateReverted}
                />
            ) : null}
            <PlayTurnStatus proof={playTurnProof} pending={analystPending && !loading} />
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
            {storyChoicesEnabled && (storyChoices.length || choicesBusy || (!loading && !generating)) ? (
                <div className="et-next-lines" aria-label="Suggested lines">
                    <div className="et-next-lines__head">
                        <span className="et-next-lines__label" aria-live="polite">
                            {choicesBusy ? 'Suggesting next lines…' : 'Suggested lines'}
                        </span>
                        <button
                            type="button"
                            className="et-btn et-btn--sm"
                            disabled={loading || generating || godPaused || !backendReady || choicesBusy}
                            onClick={() => onRefreshStoryChoices?.({
                                reroll: storyChoices.length > 0,
                            })}
                        >
                            {storyChoices.length ? 'New lines' : 'Suggest lines'}
                        </button>
                    </div>
                    {choicesBusy ? null : (
                        <div className="et-next-lines__rail">
                            {storyChoices.map((line) => (
                                <button
                                    key={line}
                                    type="button"
                                    className="et-btn et-next-lines__choice"
                                    disabled={loading || generating || godPaused || !backendReady}
                                    onClick={() => onChooseStoryChoice?.(line)}
                                >
                                    {suggestionBeats(line, proseMarkers).map((seg, beatIdx) => (
                                        <span
                                            key={`${seg.type}-${beatIdx}`}
                                            className={`et-next-lines__beat et-next-lines__beat--${seg.type}`}
                                        >
                                            {suggestionBeatText(seg)}
                                        </span>
                                    ))}
                                </button>
                            ))}
                        </div>
                    )}
                </div>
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
            {findOpen ? (
                <div className="play-find-bar" role="search">
                    <input
                        ref={findInputRef}
                        className="play-find-bar__input wing-search"
                        value={findQuery}
                        onChange={(event) => onFindQuery?.(event.target.value)}
                        onKeyDown={(event) => {
                            if (event.key === 'Escape') {
                                event.preventDefault();
                                onFindClose?.();
                                return;
                            }
                            if (event.key === 'Enter') {
                                event.preventDefault();
                                onFindStep?.(event.shiftKey ? -1 : 1);
                            }
                        }}
                        placeholder="Find in this chat"
                        aria-label="Find in this chat"
                    />
                    <span className="play-find-bar__count">
                        {findQuery.trim()
                            ? (findCount ? `${findIndex} of ${findCount}` : 'No matches')
                            : ''}
                    </span>
                    <GhostButton
                        type="button"
                        className="play-find-bar__nav"
                        onClick={() => onFindStep?.(-1)}
                        disabled={!findCount}
                        title="Previous match"
                        aria-label="Previous match"
                    >
                        <CaretUp size={14} weight="bold" aria-hidden />
                    </GhostButton>
                    <GhostButton
                        type="button"
                        className="play-find-bar__nav"
                        onClick={() => onFindStep?.(1)}
                        disabled={!findCount}
                        title="Next match"
                        aria-label="Next match"
                    >
                        <CaretDown size={14} weight="bold" aria-hidden />
                    </GhostButton>
                    <GhostButton
                        type="button"
                        className="play-find-bar__nav"
                        onClick={() => onFindClose?.()}
                        title="Close find"
                        aria-label="Close find"
                    >
                        <X size={14} weight="bold" aria-hidden />
                    </GhostButton>
                </div>
            ) : null}
            <div id="nonQRFormItems" />
            <form
                className="input-form"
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
                    id="send_textarea"
                    ref={textareaRef}
                    value={input}
                    onChange={(e) => {
                        handleInputChange(e);
                        requestAnimationFrame(syncTextareaHeight);
                    }}
                    onKeyDown={(e) => {
                        const paired = applyAutoPairKeyDown(e, {
                            markers: proseMarkers,
                            setValue: (next) => handleInputChange({ target: { value: next } }),
                        });
                        if (paired) {
                            requestAnimationFrame(syncTextareaHeight);
                            return;
                        }
                        handleInputKeyDown(e, { loading, multilineEnter: narrow });
                    }}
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
                    enterKeyHint={narrow ? 'enter' : 'send'}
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
                <div className="play-input-aside">
                    <div className="play-input-tools">
                        {onAskToggle ? (
                        <GhostButton
                            className="play-input-find"
                            type="button"
                            disabled={!backendReady}
                            onClick={onAskToggle}
                            aria-label={askOpen ? 'Close the question' : 'Ask the narrator'}
                            aria-pressed={askOpen}
                            title="Ask the narrator"
                        >
                            <ChatCircleDots size={22} weight="bold" aria-hidden />
                        </GhostButton>
                        ) : null}
                        {!narrow ? (
                        <GhostButton
                            className={`play-input-find${findOpen ? ' play-input-find--open' : ''}`}
                            type="button"
                            onClick={() => (findOpen ? onFindClose?.() : onFindOpen?.())}
                            aria-label={findOpen ? 'Close find' : 'Find in this chat'}
                            aria-pressed={findOpen}
                            title={findOpen ? 'Close find' : 'Find'}
                        >
                            <MagnifyingGlass size={22} weight="bold" aria-hidden />
                        </GhostButton>
                        ) : null}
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
                                ? <Square size={18} weight="fill" aria-hidden />
                                : <MagicWand size={22} weight="bold" aria-hidden />}
                        </GhostButton>
                    </div>
                    <PrimaryButton
                        className={`play-input-send${generating ? ' play-input-send--stop' : ''}`}
                        type={generating ? 'button' : 'submit'}
                        disabled={godPaused || (!generating && (!backendReady || loading))}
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
                </div>
            </form>
        </div>
    );
}
