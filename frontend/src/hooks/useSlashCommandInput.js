import { useCallback, useEffect, useRef, useState } from 'react';
import { SLASH_COMMANDS, getCombinedSlashCommands } from '../constants/slashCommands';
import {
    buildParameterSuggestions,
    getSlashArgContext,
    replaceSlashArg,
} from '../utils/slashSuggestions';
import { isImeComposing } from '../utils/imeEvent';

function scrollActiveRowIntoList(root, index) {
    if (!root) return;
    const list = root.querySelector('.et-combobox__list') || root;
    const el = root.querySelector(`[data-ac-index="${index}"]`);
    if (!el || !list) return;
    const elRect = el.getBoundingClientRect();
    const listRect = list.getBoundingClientRect();
    if (elRect.top < listRect.top) {
        list.scrollTop -= listRect.top - elRect.top;
    } else if (elRect.bottom > listRect.bottom) {
        list.scrollTop += elRect.bottom - listRect.bottom;
    }
}

function suggestionValue(item) {
    return typeof item === 'string' ? item : item?.value;
}

/**
 * Two menus (Minecraft-style):
 * 1) Command menu while typing `/spa…` (no space yet)
 * 2) Argument menu after a space: `/spawn K` → names starting with K
 */
export function useSlashCommandInput({
    input,
    setInput,
    roster = [],
    characters = [],
    globalInventory = [],
    turns = [],
    worldConfig = {},
    userChar = '',
}) {
    const [showCommandHelp, setShowCommandHelp] = useState(false);
    const [filteredCommands, setFilteredCommands] = useState([]);
    const [selectedCommandIndex, setSelectedCommandIndex] = useState(0);
    const [parameterSuggestions, setParameterSuggestions] = useState([]);
    const [selectedParamIndex, setSelectedParamIndex] = useState(0);
    const [showParamSuggestions, setShowParamSuggestions] = useState(false);
    const [trailSpaceAfterParam, setTrailSpaceAfterParam] = useState(false);
    const commandMenuRef = useRef(null);
    const paramMenuRef = useRef(null);
    /** Assigned by PlayInputZone: () => void focus composer */
    const composerFocusRef = useRef(null);

    const isFullSlashHelp = input === '?' || input.trim() === '/help';
    const slashMenuCommands = isFullSlashHelp ? SLASH_COMMANDS : filteredCommands;
    const showSlashCommandMenu = showCommandHelp && slashMenuCommands.length > 0
        && (input.startsWith('/') || isFullSlashHelp);

    const refocusComposer = useCallback(() => {
        requestAnimationFrame(() => {
            try {
                composerFocusRef.current?.();
            } catch {
                /* ignore */
            }
        });
    }, []);

    useEffect(() => {
        const menuLen = isFullSlashHelp ? SLASH_COMMANDS.length : filteredCommands.length;
        if ((!input.startsWith('/') && !isFullSlashHelp) || menuLen === 0) return;
        scrollActiveRowIntoList(commandMenuRef.current, selectedCommandIndex);
    }, [selectedCommandIndex]); // eslint-disable-line react-hooks/exhaustive-deps -- only when highlight moves

    useEffect(() => {
        if (!showParamSuggestions || parameterSuggestions.length === 0) return;
        scrollActiveRowIntoList(paramMenuRef.current, selectedParamIndex);
    }, [selectedParamIndex]); // eslint-disable-line react-hooks/exhaustive-deps -- only when highlight moves

    const refreshParamMenu = useCallback((value) => {
        const { suggestions, trailSpaceAfter } = buildParameterSuggestions(value, {
            roster,
            characters,
            globalInventory,
            turns,
            worldConfig,
            userChar,
        });
        setParameterSuggestions(suggestions);
        setShowParamSuggestions(suggestions.length > 0);
        setTrailSpaceAfterParam(Boolean(trailSpaceAfter));
        setSelectedParamIndex(0);
    }, [roster, characters, globalInventory, turns, worldConfig, userChar]);

    // Roster/characters can arrive after the user already typed `/spawn K`.
    useEffect(() => {
        if (!input.startsWith('/') || !/\s/.test(input)) return;
        refreshParamMenu(input);
    }, [roster, characters, globalInventory, turns, worldConfig, userChar, input, refreshParamMenu]);

    const openCommandMenu = useCallback((prefix) => {
        const command = String(prefix || '/').toLowerCase();
        const filtered = getCombinedSlashCommands().filter((cmd) =>
            cmd.command.toLowerCase().startsWith(command),
        );
        setFilteredCommands(filtered);
        setSelectedCommandIndex(0);
        setShowCommandHelp(true);
        setShowParamSuggestions(false);
        setParameterSuggestions([]);
    }, []);

    const handleInputChange = useCallback((e) => {
        const value = e.target.value;
        setInput(value);

        if (value.startsWith('/')) {
            // Command menu: still on the command token (no whitespace yet), including bare "/".
            if (!/\s/.test(value)) {
                openCommandMenu(value);
                return;
            }
            // Argument menu: after the first space.
            setShowCommandHelp(false);
            setFilteredCommands([]);
            refreshParamMenu(value);
            return;
        }

        if (value === '?' || value.trim() === '/help') {
            setFilteredCommands(SLASH_COMMANDS);
            setSelectedCommandIndex(0);
            setShowCommandHelp(true);
            setShowParamSuggestions(false);
            setParameterSuggestions([]);
            return;
        }

        setFilteredCommands([]);
        setShowCommandHelp(false);
        setShowParamSuggestions(false);
        setParameterSuggestions([]);
    }, [openCommandMenu, refreshParamMenu, setInput]);

    const selectCommand = useCallback((command) => {
        const next = `${command} `;
        setInput(next);
        setShowCommandHelp(false);
        setFilteredCommands([]);
        // Open argument suggestions for the chosen command (empty first arg).
        refreshParamMenu(next);
        refocusComposer();
    }, [setInput, refreshParamMenu, refocusComposer]);

    const selectParameter = useCallback((param) => {
        const value = suggestionValue(param);
        if (value == null || value === '') return;
        const ctx = getSlashArgContext(input);
        const editingIndex = ctx?.editingIndex ?? 0;
        const next = replaceSlashArg(input, editingIndex, value, {
            trailSpace: trailSpaceAfterParam
                || (ctx && ['/condition', '/give', '/take', '/stat', '/good', '/bad'].includes(ctx.command)
                    && editingIndex === 0),
        });
        setInput(next);
        setShowParamSuggestions(false);
        setParameterSuggestions([]);
        if (/\s$/.test(next)) {
            refreshParamMenu(next);
        }
        refocusComposer();
    }, [input, setInput, trailSpaceAfterParam, refreshParamMenu, refocusComposer]);

    const handleKeyDown = useCallback((e) => {
        if (!input.startsWith('/') && !isFullSlashHelp) return;

        if (showSlashCommandMenu && slashMenuCommands.length > 0) {
            if (e.key === 'ArrowDown') {
                e.preventDefault();
                setSelectedCommandIndex((prev) => (prev + 1) % slashMenuCommands.length);
            } else if (e.key === 'ArrowUp') {
                e.preventDefault();
                setSelectedCommandIndex((prev) => (prev - 1 + slashMenuCommands.length) % slashMenuCommands.length);
            } else if (e.key === 'Tab') {
                e.preventDefault();
                if (slashMenuCommands[selectedCommandIndex]) {
                    selectCommand(slashMenuCommands[selectedCommandIndex].command);
                }
            } else if (e.key === 'Escape') {
                setShowCommandHelp(false);
                setFilteredCommands([]);
            }
            return;
        }

        if (showParamSuggestions && parameterSuggestions.length > 0) {
            if (e.key === 'ArrowDown') {
                e.preventDefault();
                setSelectedParamIndex((prev) => (prev + 1) % parameterSuggestions.length);
            } else if (e.key === 'ArrowUp') {
                e.preventDefault();
                setSelectedParamIndex((prev) => (prev - 1 + parameterSuggestions.length) % parameterSuggestions.length);
            } else if (e.key === 'Tab') {
                e.preventDefault();
                if (parameterSuggestions[selectedParamIndex]) {
                    selectParameter(parameterSuggestions[selectedParamIndex]);
                }
            } else if (e.key === 'Escape') {
                setShowParamSuggestions(false);
                setParameterSuggestions([]);
            }
        }
    }, [
        input, isFullSlashHelp, slashMenuCommands, selectedCommandIndex, showSlashCommandMenu,
        showParamSuggestions, parameterSuggestions, selectedParamIndex, selectCommand, selectParameter,
    ]);

    const handleInputKeyDown = useCallback((e, { loading, onSubmit, multilineEnter = false }) => {
        if (isImeComposing(e)) return;
        if (e.key === 'Enter' && !e.shiftKey && !multilineEnter) {
            e.preventDefault();
            if (loading) return;
            const trimmed = input.trim();
            if (trimmed === '?' || trimmed === '/help') return;
            const form = e.currentTarget.closest('form');
            if (form && trimmed) form.requestSubmit();
            return;
        }
        handleKeyDown(e);
        if (typeof onSubmit === 'function') onSubmit(e);
    }, [handleKeyDown, input]);

    return {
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
        setShowCommandHelp,
        setFilteredCommands,
        setShowParamSuggestions,
        setParameterSuggestions,
    };
}
