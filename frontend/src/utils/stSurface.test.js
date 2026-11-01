import { describe, expect, it } from 'vitest';
import {
    __etStub,
    __etTelemetry,
    eventSource,
    event_types,
    executeSlashCommandsWithOptions,
    extension_settings,
    formatInstructModePrompt,
    getContext,
    getRegexScripts,
    itemizedPrompts,
    runRegexScript,
    setCharacterId,
    streamingProcessor,
    registerExtensionInterceptor,
    registerSlashCommand,
    runGenerationInterceptors,
} from '../../public/et-st/impl.js';

describe('SillyTavern extension runtime surface', () => {
    it('records telemetry on stubbed exports without throwing', () => {
        const before = __etTelemetry.counts['scripts/foo.js::bar'] || 0;
        const stub = __etStub('scripts/foo.js', 'bar');
        expect(() => stub(1, 2, 3)).not.toThrow();
        expect(__etTelemetry.counts['scripts/foo.js::bar']).toBe(before + 1);
    });

    it('emits events in registration order and supports makeFirst/makeLast', async () => {
        const order = [];
        const evt = 'TEST_EVENT_ORDER';
        eventSource.on(evt, () => order.push('middle'));
        eventSource.makeFirst(evt, () => order.push('first'));
        eventSource.makeLast(evt, () => order.push('last'));
        await eventSource.emit(evt);
        expect(order).toEqual(['first', 'middle', 'last']);
    });

    it('runs generate_interceptor and executes registered slash command pipes', async () => {
        let calledWith = null;
        globalThis.testExtInterceptor = async (chatArr, contextSize, _abort, type) => {
            calledWith = { len: chatArr.length, contextSize, type };
        };
        registerExtensionInterceptor('testExtInterceptor');
        await runGenerationInterceptors([{ mes: 'hi' }], 2048, 'normal');
        expect(calledWith).toEqual({ len: 1, contextSize: 2048, type: 'normal' });

        registerSlashCommand('upper', (_args, text) => String(text || '').toUpperCase());
        const res = await executeSlashCommandsWithOptions('/echo hello world | /upper {{pipe}}');
        expect(res.pipe).toBe('HELLO WORLD');
    });

    it('exposes t on getContext for template labels and translate', () => {
        const context = getContext();
        const name = 'Inject Manager';
        expect(context.t`There are ${2} injects`).toBe('There are 2 injects');
        expect(context.t(name)).toBe(name);
        expect(context.translate('Element position')).toBe('Element position');
        expect(typeof context.uuidv4).toBe('function');
        expect(context.ConnectionManagerRequestService.sendRequest).toEqual(expect.any(Function));
        expect(context.ConnectionManagerRequestService.getProfile('elephanttavern')?.name).toBe('ElephantTavern');
    });

    it('clones extension settings and leaves unknown buckets unset', () => {
        expect(globalThis.__etStructuredClonePatched).toBe(true);
        expect(extension_settings.not_a_real_extension).toBeUndefined();
        expect(Object.keys(extension_settings)).not.toContain('not_a_real_extension');
        expect(Object.keys(extension_settings)).not.toContain('toJSON');
        const cloned = structuredClone(extension_settings);
        expect(cloned).toEqual(expect.objectContaining({
            disabledExtensions: [],
        }));
        expect(cloned).not.toBe(extension_settings);
    });

    it('provides the settings hooks extensions call while loading', () => {
        expect(formatInstructModePrompt('Mira', false, 'hello')).toBe('Mira: hello');
        expect(getRegexScripts()).toEqual([]);
        expect(runRegexScript({ findRegex: 'cat', replaceString: 'dog' }, 'a cat')).toBe('a dog');
        setCharacterId(2);
        expect(streamingProcessor.isFinished).toBe(true);
        expect(Array.isArray(itemizedPrompts)).toBe(true);
    });

    it('registers /echo so extension toasts do not throw', async () => {
        const { SlashCommandParser } = await import('../../public/et-st/impl.js');
        expect(typeof SlashCommandParser.commands.echo.callback).toBe('function');
        expect(SlashCommandParser.commands.echo.callback({ severity: 'info' }, 'hello')).toBe('hello');
    });
});
