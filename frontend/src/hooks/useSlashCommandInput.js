import { useCallback, useEffect, useRef, useState } from 'react';
import { SLASH_COMMANDS } from '../constants/slashCommands';

export function useSlashCommandInput({ input, setInput, roster = [], characters = [] }) {
    const [showCommandHelp, setShowCommandHelp] = useState(false);
    const [filteredCommands, setFilteredCommands] = useState([]);
    const [selectedCommandIndex, setSelectedCommandIndex] = useState(0);
    const [parameterSuggestions, setParameterSuggestions] = useState([]);
    const [selectedParamIndex, setSelectedParamIndex] = useState(0);
    const [showParamSuggestions, setShowParamSuggestions] = useState(false);
    const commandMenuRef = useRef(null);
    const paramMenuRef = useRef(null);

    const isFullSlashHelp = input === '?' || input.trim() === '/help';
    const slashMenuCommands = isFullSlashHelp ? SLASH_COMMANDS : filteredCommands;
    const showSlashCommandMenu = showCommandHelp && slashMenuCommands.length > 0
        && (input.startsWith('/') || isFullSlashHelp);

    useEffect(() => {
        const menuLen = isFullSlashHelp ? SLASH_COMMANDS.length : filteredCommands.length;
        if ((!input.startsWith('/') && !isFullSlashHelp) || menuLen === 0) return;
        const root = commandMenuRef.current;
        if (!root) return;
        const el = root.querySelector(`[data-ac-index="${selectedCommandIndex}"]`);
        el?.scrollIntoView({ block: 'nearest', behavior: 'smooth' });
    }, [selectedCommandIndex, filteredCommands, input, isFullSlashHelp]);

    useEffect(() => {
        if (!showParamSuggestions || parameterSuggestions.length === 0) return;
        const root = paramMenuRef.current;
        if (!root) return;
        const el = root.querySelector(`[data-ac-index="${selectedParamIndex}"]`);
        el?.scrollIntoView({ block: 'nearest', behavior: 'smooth' });
    }, [selectedParamIndex, parameterSuggestions, showParamSuggestions]);

    const handleInputChange = useCallback((e) => {
        const value = e.target.value;
        setInput(value);

        if (value.startsWith('/')) {
            const parts = value.trim().split(' ');
            const command = parts[0].toLowerCase();

            if (parts.length === 1) {
                const filtered = SLASH_COMMANDS.filter((cmd) =>
                    cmd.command.toLowerCase().startsWith(command),
                );
                setFilteredCommands(filtered);
                setSelectedCommandIndex(0);
                setShowCommandHelp(true);
                setShowParamSuggestions(false);
            } else if (parts.length >= 2) {
                setShowCommandHelp(false);
                const currentParam = parts[parts.length - 1].toLowerCase();

                if (command === '/spawn') {
                    const availableChars = roster.filter((name) =>
                        !characters.some((char) => char.name.toLowerCase() === name.toLowerCase()),
                    );
                    setParameterSuggestions(availableChars.filter((name) =>
                        name.toLowerCase().includes(currentParam.replace(/"/g, '')),
                    ));
                    setShowParamSuggestions(true);
                } else if (
                    command === '/damage' || command === '/heal' || command === '/remove'
                    || command === '/dead' || command === '/give' || command === '/take' || command === '/inv'
                ) {
                    const currentChars = characters.map((char) => char.name);
                    setParameterSuggestions(currentChars.filter((name) =>
                        name.toLowerCase().includes(currentParam),
                    ));
                    setShowParamSuggestions(true);
                } else if (command === '/condition') {
                    const statusEffects = [
                        'stunned', 'burnout', 'paralyzed', 'unconscious', 'frozen',
                        'incapacitated', 'bleeding', 'poisoned', 'burning',
                    ];
                    setParameterSuggestions(statusEffects.filter((effect) =>
                        effect.toLowerCase().includes(currentParam.replace(/"/g, '')),
                    ));
                    setShowParamSuggestions(true);
                } else {
                    setShowParamSuggestions(false);
                }
                setSelectedParamIndex(0);
            }
        } else if (value === '?' || value.trim() === '/help') {
            setFilteredCommands(SLASH_COMMANDS);
            setSelectedCommandIndex(0);
            setShowCommandHelp(true);
            setShowParamSuggestions(false);
        } else {
            setFilteredCommands([]);
            setShowCommandHelp(false);
            setShowParamSuggestions(false);
        }
    }, [characters, roster, setInput]);

    const selectCommand = useCallback((command) => {
        setInput(`${command} `);
        setShowCommandHelp(false);
        setFilteredCommands([]);
    }, [setInput]);

    const selectParameter = useCallback((param) => {
        const parts = input.trim().split(' ');
        const needsQuotes = param.includes(' ');
        const paramToAdd = needsQuotes ? `"${param}"` : param;
        const newInput = `${input.substring(0, input.lastIndexOf(' ') + 1)}${paramToAdd}`;
        setInput(newInput + (parts[0] === '/condition' && parts.length === 2 ? ' ' : ''));
        setShowParamSuggestions(false);
        setParameterSuggestions([]);
    }, [input, setInput]);

    const handleKeyDown = useCallback((e) => {
        if (!input.startsWith('/') && !isFullSlashHelp) return;

        const parts = input.trim().split(' ');

        if ((parts.length === 1 || isFullSlashHelp) && slashMenuCommands.length > 0) {
            if (e.key === 'ArrowDown') {
                e.preventDefault();
                setSelectedCommandIndex((prev) => (prev + 1) % slashMenuCommands.length);
            } else if (e.key === 'ArrowUp') {
                e.preventDefault();
                setSelectedCommandIndex((prev) => (prev - 1 + slashMenuCommands.length) % slashMenuCommands.length);
            } else if (e.key === 'Tab') {
                e.preventDefault();
                if (slashMenuCommands[selectedCommandIndex]) {
                    setInput(`${slashMenuCommands[selectedCommandIndex].command} `);
                }
            } else if (e.key === 'Escape') {
                setShowCommandHelp(false);
                setFilteredCommands([]);
            }
        } else if (parts.length >= 2 && showParamSuggestions && parameterSuggestions.length > 0) {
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
        input, isFullSlashHelp, slashMenuCommands, selectedCommandIndex,
        showParamSuggestions, parameterSuggestions, selectedParamIndex, selectParameter, setInput,
    ]);

    const handleInputKeyDown = useCallback((e, { loading, onSubmit }) => {
        if (e.key === 'Enter' && !e.shiftKey) {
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
