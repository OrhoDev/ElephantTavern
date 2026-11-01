/**
 * Spike: load SillyTavern extensions on a host that is not SillyTavern.
 * 1. Summarize evaluates, inits, and injects one summary.
 * 2. Vector Storage evaluates, inits, and its generation interceptor
 *    pulls one older message into the prompt.
 *
 * The extension source is AGPL. It is downloaded into a temp directory and
 * never written into this repo. The stubs below are the host.
 *
 * Run from frontend/: node scripts/st-memory-host-spike.mjs
 */

import { mkdtemp, mkdir, writeFile, readFile } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import path from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';
import { register } from 'node:module';

const RELEASE = 'https://raw.githubusercontent.com/SillyTavern/SillyTavern/release/public/scripts/extensions';
const MEMORY_URL = `${RELEASE}/memory/index.js`;
const VECTORS_URL = `${RELEASE}/vectors/index.js`;
const FALLBACK_MEMORY = path.join(tmpdir(), 'st-memory.js');

const root = await mkdtemp(path.join(tmpdir(), 'et-st-host-'));
const scripts = path.join(root, 'scripts');
const memoryDir = path.join(scripts, 'extensions', 'memory');
const vectorsDir = path.join(scripts, 'extensions', 'vectors');
await mkdir(path.join(scripts, 'slash-commands'), { recursive: true });
await mkdir(path.join(scripts, 'macros'), { recursive: true });
await mkdir(memoryDir, { recursive: true });
await mkdir(vectorsDir, { recursive: true });

const memorySource = await loadExtensionSource(MEMORY_URL, "const MODULE_NAME = '1_memory'", FALLBACK_MEMORY);
await writeFile(path.join(memoryDir, 'index.js'), memorySource);
const vectorsSource = await loadExtensionSource(VECTORS_URL, 'vectors_rearrangeChat');
await writeFile(path.join(vectorsDir, 'index.js'), vectorsSource);
await writeFile(path.join(vectorsDir, 'webllm.js'), 'export class WebLlmVectorProvider { async loadModel() {} }\n');

await writeFile(path.join(root, 'host-state.js'), hostStateSource());
await writeFile(path.join(root, 'script.js'), "export * from './host-state.js';\n");
await writeFile(path.join(scripts, 'extensions.js'), "export * from '../host-state.js';\n");
await writeFile(path.join(scripts, 'utils.js'), "export * from '../host-state.js';\n");
await writeFile(path.join(scripts, 'group-chats.js'), "export * from '../host-state.js';\n");
await writeFile(path.join(scripts, 'power-user.js'), "export * from '../host-state.js';\n");
await writeFile(path.join(scripts, 'RossAscends-mods.js'), "export * from '../host-state.js';\n");
await writeFile(path.join(scripts, 'tokenizers.js'), "export * from '../host-state.js';\n");
await writeFile(path.join(scripts, 'constants.js'), "export * from '../host-state.js';\n");
await writeFile(path.join(scripts, 'reasoning.js'), "export * from '../host-state.js';\n");
await writeFile(path.join(scripts, 'macros.js'), "export * from '../host-state.js';\n");
await writeFile(path.join(scripts, 'macros', 'macro-system.js'), "export * from '../../host-state.js';\n");
await writeFile(path.join(scripts, 'extensions', 'shared.js'), "export * from '../../host-state.js';\n");
await writeFile(path.join(scripts, 'slash-commands', 'SlashCommandParser.js'), "export * from '../../host-state.js';\n");
await writeFile(path.join(scripts, 'slash-commands', 'SlashCommand.js'), "export * from '../../host-state.js';\n");
await writeFile(path.join(scripts, 'slash-commands', 'SlashCommandArgument.js'), "export * from '../../host-state.js';\n");
await writeFile(path.join(scripts, 'slash-commands', 'SlashCommandCommonEnumsProvider.js'), "export * from '../../host-state.js';\n");
await writeFile(path.join(scripts, 'slash-commands', 'SlashCommandEnumValue.js'), "export * from '../../host-state.js';\n");
await writeFile(path.join(scripts, 'slash-commands', 'SlashCommandReturnHelper.js'), "export * from '../../host-state.js';\n");
await writeFile(path.join(scripts, 'secrets.js'), "export * from '../host-state.js';\n");
await writeFile(path.join(scripts, 'chats.js'), "export * from '../host-state.js';\n");
await writeFile(path.join(scripts, 'world-info.js'), "export * from '../host-state.js';\n");
await writeFile(path.join(scripts, 'textgen-settings.js'), "export * from '../host-state.js';\n");
await writeFile(path.join(scripts, 'openai.js'), "export * from '../host-state.js';\n");

process.env.ST_MACROS_URL = pathToFileURL(path.join(scripts, 'macros.js')).href;
const here = path.dirname(fileURLToPath(import.meta.url));
register(pathToFileURL(path.join(here, 'st-import-hook.mjs')).href, {
    parentURL: import.meta.url,
});

installGlobals();

const memoryUrl = pathToFileURL(path.join(memoryDir, 'index.js')).href;
let memory;
try {
    memory = await import(memoryUrl);
} catch (error) {
    console.error('IMPORT FAILED');
    console.error(error);
    process.exitCode = 1;
    process.exit();
}

const host = await import(pathToFileURL(path.join(root, 'host-state.js')).href);

if (memory.MODULE_NAME !== '1_memory') {
    fail(`MODULE_NAME is ${memory.MODULE_NAME}, expected 1_memory`);
}
if (typeof memory.init !== 'function') {
    fail('init is not a function');
}

host.extension_settings.memory.source = 'main';
host.extension_settings.memory.promptInterval = 1;
host.state.chat.push(
    { name: 'You', is_user: true, mes: 'I drop the sword in the river.' },
    { name: 'Ren', is_user: false, mes: 'The sword is gone. The river keeps it.' },
);

await memory.init();

if (!host.state.commands.some((command) => command.name === 'summarize')) {
    fail('init did not register /summarize');
}
if (!host.state.listeners.CHARACTER_MESSAGE_RENDERED?.length) {
    fail('init did not subscribe to CHARACTER_MESSAGE_RENDERED');
}

await host.eventSource.emit(host.event_types.CHARACTER_MESSAGE_RENDERED);
await waitFor(() => host.state.quietCalls.length > 0, 2000);

const prompt = host.state.prompts['1_memory'];
const saved = host.state.chat[0]?.extra?.memory;
const quiet = host.state.quietCalls[0];

console.log(JSON.stringify({
    root,
    moduleName: memory.MODULE_NAME,
    command: host.state.commands.map((command) => command.name),
    listeners: Object.keys(host.state.listeners),
    quietPrompt: quiet?.quietPrompt?.slice(0, 180),
    injection: prompt,
    savedOnMessage: saved,
    saveChatCalls: host.state.saveChatCount,
}, null, 2));

if (!quiet?.quietPrompt?.includes('Summarize')) {
    fail('generateQuietPrompt was not called with the summary instructions');
}
if (!prompt || prompt.value !== '[Summary: The river kept the sword.]') {
    fail(`prompt injection was ${JSON.stringify(prompt)}`);
}
if (saved !== 'The river kept the sword.') {
    fail(`message extra.memory was ${JSON.stringify(saved)}`);
}

console.log('PASS: memory extension evaluated, init ran, and one summary was injected.');
await runVectors(host, root);

async function runVectors(host, rootDir) {
    const vectors = await import(pathToFileURL(path.join(rootDir, 'scripts', 'extensions', 'vectors', 'index.js')).href);
    if (typeof globalThis.vectors_rearrangeChat !== 'function') {
        fail('vectors_rearrangeChat was not registered at import');
    }
    if (typeof vectors.init !== 'function') {
        fail('vectors init is not a function');
    }

    host.state.chat.length = 0;
    host.state.prompts = {};
    host.extension_settings.vectors = {
        enabled_chats: true,
        protect: 1,
        query: 2,
        insert: 3,
    };

    const past = { name: 'Ren', is_user: false, mes: 'The sword was on the table yesterday.' };
    const mid = { name: 'You', is_user: true, mes: 'We left the tavern.' };
    const now = { name: 'Ren', is_user: false, mes: 'Now we stand at the river.' };
    host.state.chat.push(past, mid, now);
    const pastHash = host.getStringHash(past.mes);

    const originalFetch = globalThis.fetch;
    globalThis.fetch = async (url, options = {}) => {
        const target = String(url);
        if (target === MEMORY_URL || target === VECTORS_URL) {
            return originalFetch(url, options);
        }
        if (target.includes('/api/vector/query')) {
            return {
                ok: true,
                json: async () => ({ hashes: [pastHash], metadata: [] }),
            };
        }
        return { ok: false, status: 404, json: async () => ({}) };
    };

    try {
        await vectors.init();
        const chat = host.state.chat.slice();
        await globalThis.vectors_rearrangeChat(chat, 2048, () => {}, 'normal');
        const injection = host.state.prompts['3_vectors'];
        console.log(JSON.stringify({
            commands: host.state.commands.map((command) => command.name).filter((name) => name.startsWith('db-') || name.startsWith('vector-')),
            injection,
            chatAfter: chat.map((message) => message.mes),
            removedPast: !chat.includes(past),
        }, null, 2));
        if (!host.state.commands.some((command) => command.name === 'db-ingest')) {
            fail('vectors init did not register /db-ingest');
        }
        if (!injection?.value?.includes('The sword was on the table yesterday.')) {
            fail(`vector injection was ${JSON.stringify(injection)}`);
        }
        if (chat.includes(past)) {
            fail('interceptor left the matched message in the chat array');
        }
        if (!chat.includes(now)) {
            fail('interceptor removed the protected tail message');
        }
    } finally {
        globalThis.fetch = originalFetch;
    }

    console.log('PASS: vector extension evaluated, init ran, and the interceptor injected one past message.');
}

function fail(message) {
    console.error(`FAIL: ${message}`);
    process.exitCode = 1;
    process.exit();
}

async function waitFor(predicate, timeoutMs) {
    const start = Date.now();
    while (!predicate()) {
        if (Date.now() - start > timeoutMs) {
            fail('timed out waiting for the summary call');
        }
        await new Promise((resolve) => setTimeout(resolve, 10));
    }
}

async function loadExtensionSource(url, marker, fallbackPath) {
    try {
        const response = await fetch(url);
        if (!response.ok) {
            throw new Error(`${response.status} ${response.statusText}`);
        }
        const text = await response.text();
        if (!text.includes(marker)) {
            throw new Error(`downloaded file did not contain ${marker}`);
        }
        console.log(`fetched ${url} (${text.length} bytes)`);
        return text;
    } catch (error) {
        if (!fallbackPath) {
            throw error;
        }
        console.warn(`fetch failed (${error.message}); trying ${fallbackPath}`);
        return readFile(fallbackPath, 'utf8');
    }
}

function installGlobals() {
    // Any jQuery call returns the same chain. val() with no arguments is the
    // only read. The extension's settings HTML is not a real document.
    const chain = () => {
        const node = new Proxy(function jqueryChain() { return node; }, {
            get(_target, prop) {
                if (prop === 'length') return 0;
                if (prop === 'then') return undefined;
                return (...args) => {
                    if (prop === 'val' && args.length === 0) return '';
                    if (prop === 'prop' && args[0] === 'checked' && args.length === 1) return false;
                    if (prop === 'fadeOut' && typeof args[1] === 'function') args[1]();
                    return node;
                };
            },
        });
        return node;
    };
    globalThis.$ = chain;
    globalThis.jQuery = chain;
    globalThis.toastr = {
        info() {},
        warning() {},
        error() {},
        success() {},
        clear() {},
    };
}

function hostStateSource() {
    return String.raw`
export const state = {
    chat: [],
    chatId: 'spike-chat',
    prompts: {},
    quietCalls: [],
    commands: [],
    macros: [],
    listeners: {},
    saveChatCount: 0,
};

export const event_types = {
    CHAT_CHANGED: 'CHAT_CHANGED',
    CHARACTER_MESSAGE_RENDERED: 'CHARACTER_MESSAGE_RENDERED',
    MESSAGE_DELETED: 'MESSAGE_DELETED',
    MESSAGE_UPDATED: 'MESSAGE_UPDATED',
    MESSAGE_EDITED: 'MESSAGE_EDITED',
    MESSAGE_SENT: 'MESSAGE_SENT',
    MESSAGE_RECEIVED: 'MESSAGE_RECEIVED',
    MESSAGE_SWIPED: 'MESSAGE_SWIPED',
    CHAT_DELETED: 'CHAT_DELETED',
    GROUP_CHAT_DELETED: 'GROUP_CHAT_DELETED',
    FILE_ATTACHMENT_DELETED: 'FILE_ATTACHMENT_DELETED',
    EXTENSION_SETTINGS_LOADED: 'EXTENSION_SETTINGS_LOADED',
    SECRET_WRITTEN: 'SECRET_WRITTEN',
    SECRET_DELETED: 'SECRET_DELETED',
    SECRET_ROTATED: 'SECRET_ROTATED',
};

export const eventSource = {
    on(type, handler) {
        (state.listeners[type] ??= []).push(handler);
    },
    makeLast(type, handler) {
        this.on(type, handler);
    },
    async emit(type, ...args) {
        for (const handler of state.listeners[type] ?? []) {
            await handler(...args);
        }
    },
};

export const extension_prompt_types = { NONE: -1, IN_PROMPT: 0, IN_CHAT: 1, BEFORE_PROMPT: 2 };
export const extension_prompt_roles = { SYSTEM: 0, USER: 1, ASSISTANT: 2 };

export function setExtensionPrompt(key, value, position, depth, scan = false, role = 0) {
    state.prompts[key] = { value: String(value), position, depth, scan, role };
}

export async function generateQuietPrompt(params) {
    state.quietCalls.push(params);
    return 'The river kept the sword.';
}

export async function generateRaw(params) {
    state.quietCalls.push(params);
    return 'raw';
}

export function getMaxPromptTokens() { return 2048; }
export function getCurrentChatId() { return state.chatId; }
export function getRequestHeaders() { return { 'Content-Type': 'application/json' }; }
export function substituteParamsExtended(text, extra = {}) {
    return String(text).replace(/\{\{(\w+)\}\}/g, (_, key) => extra[key] ?? '');
}
export function substituteParams(text) { return substituteParamsExtended(text); }

export let is_send_press = false;
export let streamingProcessor = null;
export const animation_duration = 0;
export const animation_easing = 'linear';
export function activateSendButtons() {}
export function deactivateSendButtons() {}
export function saveSettingsDebounced() {}

export function getContext() {
    return {
        chat: state.chat,
        characterId: 1,
        groupId: null,
        chatId: 'spike',
        saveChat() { state.saveChatCount += 1; },
    };
}

export const extension_settings = { memory: {} };
export const modules = [];
export async function renderExtensionTemplateAsync() {
    return '<div id="memory_contents"></div>';
}
export function getApiUrl() { return 'http://127.0.0.1:9'; }
export async function doExtrasFetch() { throw new Error('extras not used'); }

export function getStringHash(value) {
    let hash = 0;
    const text = String(value ?? '');
    for (let i = 0; i < text.length; i++) hash = (hash * 31 + text.charCodeAt(i)) | 0;
    return String(hash);
}
export function debounce(fn) { return (...args) => fn(...args); }
export async function waitUntilCondition(predicate) {
    if (!predicate()) throw new Error('condition was false');
}
export function extractAllWords(value) {
    return String(value ?? '').split(/\s+/).filter(Boolean);
}
export function isTrueBoolean(value) { return value === true || value === 'true'; }

export let selected_group = null;
export let is_group_generating = false;
export const power_user = { experimental_macro_engine: false };
export function loadMovingUIState() {}
export function dragElement() {}

export const tokenizers = { GPT2: 'gpt2' };
export function getTextTokens() { return []; }
export async function getTokenCountAsync(text) { return Math.ceil(String(text ?? '').length / 4); }

export const debounce_timeout = { relaxed: 100 };

export const SlashCommandParser = {
    addCommandObject(command) { state.commands.push(command); },
};
export const SlashCommand = { fromProps(props) { return props; } };
export class SlashCommandArgument {
    constructor(...args) { this.args = args; }
    static fromProps(props) { return props; }
}
export class SlashCommandNamedArgument {
    static fromProps(props) { return props; }
}
export const ARGUMENT_TYPE = { STRING: 'string', BOOLEAN: 'boolean' };
export const commonEnumProviders = { boolean: () => () => [] };

export const macros = { register(name) { state.macros.push(name); } };
export const MacroCategory = { CHAT: 'chat' };
export const MacrosParser = { registerMacro(name) { state.macros.push(name); } };

export function removeReasoningFromString(value) { return value; }
export function countWebLlmTokens() { return 0; }
export function generateWebLlmChatPrompt() { return ''; }
export function getWebLlmContextSize() { return 0; }
export function isWebLlmSupported() { return false; }

export class ModuleWorkerWrapper {
    constructor(fn) { this.fn = fn; }
    async update(...args) { return this.fn?.(...args); }
}
export function openThirdPartyExtensionMenu() {}

export function collapseNewlines(value) { return String(value ?? ''); }
export function registerDebugFunction() {}
export function onlyUnique(value, index, list) { return list.indexOf(value) === index; }
export function splitRecursive(value) { return [String(value ?? '')]; }
export function trimToStartSentence(value) { return value || ''; }
export function trimToEndSentence(value) { return value || ''; }
export function escapeHtml(value) { return String(value ?? ''); }

export const SECRET_KEYS = {
    OPENAI: 'openai',
    ELECTRONHUB: 'electronhub',
    CHUTES: 'chutes',
    NANOGPT: 'nanogpt',
    OPENROUTER: 'openrouter',
    MAKERSUITE: 'makersuite',
    VERTEXAI: 'vertexai',
    VERTEXAI_SERVICE_ACCOUNT: 'vertexai_service_account',
    MISTRALAI: 'mistralai',
    TOGETHERAI: 'togetherai',
    NOMICAI: 'nomicai',
    COHERE: 'cohere',
    WORKERS_AI: 'workers_ai',
    SILICONFLOW: 'siliconflow',
};
export const secret_state = {};
export function getDataBankAttachments() { return []; }
export function getDataBankAttachmentsForSource() { return []; }
export function getFileAttachment() { return null; }
export function getSortedEntries() { return []; }
export const textgen_types = {};
export const textgenerationwebui_settings = {};
export const oai_settings = {
    siliconflow_endpoint: '',
    workers_ai_account_id: '',
    vertexai_auth_mode: '',
    vertexai_region: '',
    vertexai_express_project_id: '',
};

export class SlashCommandEnumValue {
    constructor(...args) { this.args = args; }
}
export const enumTypes = { enum: 'enum', name: 'name' };
export const slashCommandReturnHelper = {
    enumList() { return []; },
    doReturn(_type, value) { return value; },
};
`;
}
