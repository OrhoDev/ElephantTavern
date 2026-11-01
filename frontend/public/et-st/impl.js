/**
 * ElephantTavern implementation backing the generated SillyTavern surface.
 *
 * All generated modules (/script.js, /lib.js, /scripts/**) import from here.
 * Ledger truth (HP, inventory, location, relations) remains owned by Python + SQLite.
 */

const MOUNT_ID = "et-st-extension-mount";

export const __etTelemetry = {
    counts: {},
    effects: [],
    miss(name) {
        const key = String(name || "unknown");
        this.counts[key] = (this.counts[key] || 0) + 1;
        if (typeof globalThis !== "undefined" && globalThis.__etStTelemetry && globalThis.__etStTelemetry !== this) {
            try { globalThis.__etStTelemetry.miss(key); } catch {}
        }
    },
    effect(kind) {
        const key = String(kind || "effect");
        if (!this.effects.includes(key)) this.effects.push(key);
        if (typeof globalThis !== "undefined" && globalThis.__etStTelemetry && globalThis.__etStTelemetry !== this) {
            try { globalThis.__etStTelemetry.effect?.(key); } catch {}
        }
    },
};

function jsonClone(value) {
    return JSON.parse(JSON.stringify(value ?? null));
}

/** ST extensions call structuredClone on settings proxies; native clone throws DataCloneError. */
function installStructuredCloneFallback() {
    const root = typeof globalThis !== "undefined" ? globalThis : null;
    if (!root || typeof root.structuredClone !== "function" || root.__etStructuredClonePatched) return;
    const native = root.structuredClone.bind(root);
    root.structuredClone = (value, options) => {
        try {
            return native(value, options);
        } catch (err) {
            try {
                return jsonClone(value);
            } catch {
                throw err;
            }
        }
    };
    root.__etStructuredClonePatched = true;
}
installStructuredCloneFallback();

export function __etStub(modulePath, exportName) {
    const label = `${modulePath}::${exportName}`;
    const fn = function (...args) {
        __etTelemetry.miss(label);
        void args;
        return __etStub(modulePath, `${exportName}()`);
    };
    return new Proxy(fn, {
        get(target, prop) {
            if (prop === "then" || prop === Symbol.toPrimitive || prop === "valueOf") return undefined;
            if (prop === "toString") return () => "";
            if (prop === Symbol.iterator) return function* () {};
            if (prop === "fromProps") return (props) => props || {};
            if (prop === "includes" || prop === "some" || prop === "every" || prop === "has") return () => false;
            if (prop === "indexOf" || prop === "findIndex") return () => -1;
            if (prop === "map" || prop === "filter" || prop === "slice" || prop === "concat" || prop === "flat" || prop === "keys" || prop === "values" || prop === "entries" || prop === "enumList") return () => [];
            if (prop === "forEach" || prop === "push" || prop === "unshift" || prop === "splice" || prop === "on" || prop === "off" || prop === "emit" || prop === "add" || prop === "delete" || prop === "set") return () => {};
            if (prop === "find" || prop === "get" || prop === "pop" || prop === "shift") return () => undefined;
            if (prop === "split") return () => [];
            if (prop === "trim" || prop === "toLowerCase" || prop === "toUpperCase" || prop === "replace") return () => "";
            if (prop === "length" || prop === "size") return 0;
            if (prop in target) return target[prop];
            return __etStub(modulePath, `${exportName}.${String(prop)}`);
        },
        apply(_target, _thisArg, args) {
            __etTelemetry.miss(label);
            void args;
            return __etStub(modulePath, `${exportName}()`);
        },
        construct(_target, args) {
            __etTelemetry.miss(label);
            return Object.assign(__etStub(modulePath, `new ${exportName}`), args[0] || {});
        },
    });
}

export const extension_prompt_types = {
    NONE: -1,
    IN_PROMPT: 0,
    IN_CHAT: 1,
    BEFORE_PROMPT: 2,
};

export const extension_prompt_roles = {
    SYSTEM: 0,
    USER: 1,
    ASSISTANT: 2,
};

const _POSITION = {
    [extension_prompt_types.BEFORE_PROMPT]: "before_prompt",
    [extension_prompt_types.IN_PROMPT]: "in_prompt",
    [extension_prompt_types.IN_CHAT]: "in_chat",
};

const _ROLE = {
    [extension_prompt_roles.SYSTEM]: "system",
    [extension_prompt_roles.USER]: "user",
    [extension_prompt_roles.ASSISTANT]: "assistant",
};

const listeners = {};

export const event_types = new Proxy(
    {
        APP_READY: "APP_READY",
        CHAT_CHANGED: "CHAT_CHANGED",
        MESSAGE_SENT: "MESSAGE_SENT",
        USER_MESSAGE_RENDERED: "USER_MESSAGE_RENDERED",
        CHARACTER_MESSAGE_RENDERED: "CHARACTER_MESSAGE_RENDERED",
        MESSAGE_RECEIVED: "MESSAGE_RECEIVED",
        MESSAGE_DELETED: "MESSAGE_DELETED",
        MESSAGE_UPDATED: "MESSAGE_UPDATED",
        MESSAGE_EDITED: "MESSAGE_EDITED",
        MESSAGE_SWIPED: "MESSAGE_SWIPED",
        GENERATION_STARTED: "GENERATION_STARTED",
        GENERATION_AFTER_COMMANDS: "GENERATION_AFTER_COMMANDS",
        GENERATION_STOPPED: "GENERATION_STOPPED",
        GENERATION_ENDED: "GENERATION_ENDED",
        SETTINGS_LOADED: "SETTINGS_LOADED",
        SETTINGS_UPDATED: "SETTINGS_UPDATED",
        EXTRAS_CONNECTED: "EXTRAS_CONNECTED",
        GROUP_UPDATED: "GROUP_UPDATED",
        WORLDINFO_UPDATED: "WORLDINFO_UPDATED",
        CHARACTER_FIRST_MESSAGE_SELECTED: "CHARACTER_FIRST_MESSAGE_SELECTED",
    },
    {
        get(target, prop) {
            if (typeof prop === "symbol") return target[prop];
            if (!(prop in target)) target[prop] = String(prop);
            return target[prop];
        },
    }
);

export const eventSource = {
    _listeners: listeners,
    on(type, handler) {
        if (typeof handler !== "function") return;
        if (type === "APP_READY" && typeof window !== "undefined" && window.__etStAppReadyEmitted) {
            queueMicrotask(() => {
                Promise.resolve(handler()).catch(() => {});
            });
            return;
        }
        (listeners[type] ??= []).push(handler);
    },
    once(type, handler) {
        if (typeof handler !== "function") return;
        const wrapped = async (...args) => {
            this.removeListener(type, wrapped);
            return handler(...args);
        };
        this.on(type, wrapped);
    },
    makeLast(type, handler) {
        this.on(type, handler);
    },
    makeFirst(type, handler) {
        if (typeof handler === "function") (listeners[type] ??= []).unshift(handler);
    },
    removeListener(type, handler) {
        const arr = listeners[type];
        if (!Array.isArray(arr)) return;
        const idx = arr.indexOf(handler);
        if (idx >= 0) arr.splice(idx, 1);
    },
    async emit(type, ...args) {
        for (const handler of [...(listeners[type] ?? [])]) {
            try {
                await Promise.race([
                    Promise.resolve().then(() => handler(...args)),
                    new Promise((resolve) => setTimeout(resolve, 50)),
                ]);
            } catch {}
        }
    },
    async emitAndWait(type, ...args) {
        return this.emit(type, ...args);
    },
};

async function postJson(url, body) {
    const response = await fetch(url, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body ?? {}),
    });
    const data = await response.json().catch(() => ({}));
    if (!response.ok) {
        const detail = data.detail || response.statusText;
        throw new Error(typeof detail === "string" ? detail : "extension host refused the call");
    }
    return data;
}

const macroTable = new Map();

export function registerMacro(name, value, description = "") {
    if (!name) return;
    __etTelemetry.effect("macro");
    macroTable.set(String(name).toLowerCase(), { value, description });
}

export const MacrosParser = {
    registerMacro(name, value, description = "") {
        registerMacro(name, value, description);
    },
    unregisterMacro(name) {
        macroTable.delete(String(name || "").toLowerCase());
    },
};

export const MacroCategory = {
    CHAT: "chat",
    STATE: "state",
    VARIABLE: "variable",
    TIME: "time",
    CORE: "core",
};

export const macros = {
    register(name, def = {}) {
        registerMacro(name, def.handler || def.value || (() => ""), def.description || "");
    },
    registry: {
        registerMacro(name, value, description = "") {
            registerMacro(name, value, description);
        },
    },
};

export let chat = [];
export let chat_metadata = {};
export let characters = [];
export let this_chid = 0;
export let name1 = "You";
export let name2 = "";
export let is_send_press = false;
export const streamingProcessor = {
    isStopped: false,
    isFinished: true,
    generator: null,
    abortController: typeof AbortController !== "undefined" ? new AbortController() : null,
};
export function setCharacterId(id) {
    const next = Number(id);
    if (Number.isFinite(next)) this_chid = next;
}
export function setCharacterName(name) {
    const label = String(name ?? "");
    const row = characters[this_chid];
    if (row && typeof row === "object") row.name = label;
}
export function formatInstructModePrompt(name, isUser, message) {
    const body = String(message ?? "");
    const who = String(name || (isUser ? name1 : name2) || "").trim();
    if (who && body) return `${who}: ${body}`;
    return body || who;
}
export function getRegexScripts() {
    const raw = extension_settings.regex;
    return Array.isArray(raw) ? raw : [];
}
export function runRegexScript(script, text) {
    let out = String(text ?? "");
    if (!script || typeof script !== "object") return out;
    const find = script.findRegex ?? script.find ?? "";
    const replace = script.replaceString ?? script.replace ?? "";
    if (!find) return out;
    try {
        return out.replace(parseRegexFromString(String(find)), String(replace));
    } catch {
        return out;
    }
}
export const itemizedPrompts = [];
export const animation_duration = 0;
export const animation_easing = "linear";
export let selected_group = null;
export let is_group_generating = false;
export let groups = [];
export let main_api = "openai";
export let online_status = "connected";

const localVars = {};
const globalVars = {};

export function evaluateMacros(text, extra = {}) {
    let out = String(text ?? "");
    out = out.replace(/\{\{user\}\}/gi, () => name1 || "You");
    out = out.replace(/\{\{char\}\}/gi, () => name2 || "Narrator");
    out = out.replace(/\{\{getvar::([^}]+)\}\}/gi, (_, k) => String(localVars[k.trim()] ?? ""));
    out = out.replace(/\{\{setvar::([^:}]+)::([^}]*)\}\}/gi, (_, k, v) => {
        localVars[k.trim()] = v;
        return "";
    });
    out = out.replace(/\{\{getglobalvar::([^}]+)\}\}/gi, (_, k) => String(globalVars[k.trim()] ?? ""));
    out = out.replace(/\{\{setglobalvar::([^:}]+)::([^}]*)\}\}/gi, (_, k, v) => {
        globalVars[k.trim()] = v;
        return "";
    });
    out = out.replace(/\{\{([A-Za-z0-9_:-]+)\}\}/g, (full, key) => {
        if (Object.prototype.hasOwnProperty.call(extra, key)) return String(extra[key] ?? "");
        const hit = macroTable.get(String(key).toLowerCase());
        if (!hit) return full;
        try {
            return typeof hit.value === "function" ? String(hit.value() ?? "") : String(hit.value ?? "");
        } catch {
            return "";
        }
    });
    return out;
}

export function substituteParams(text) {
    return evaluateMacros(text);
}

export function substituteParamsExtended(text, extra = {}) {
    return evaluateMacros(text, extra);
}

export const extension_prompts = {};

export async function setExtensionPrompt(key, value, position, depth = 0, scan = false, role = 0) {
    __etTelemetry.effect("setExtensionPrompt");
    const id = String(key || "extension");
    const resolvedText = evaluateMacros(String(value ?? ""));
    extension_prompts[id] = {
        value: resolvedText,
        position: Number(position ?? 0),
        depth: Number(depth) || 0,
        scan: Boolean(scan),
        role: Number(role) || 0,
    };
    await postJson("/api/extensions/st-facade/prompt", {
        id,
        text: resolvedText,
        position: _POSITION[position] || "in_prompt",
        depth: Number(depth) || 0,
        role: _ROLE[role] || "system",
        scan: Boolean(scan),
        ephemeral: false,
    }).catch(() => {});
}

export async function generateQuietPrompt(params = {}) {
    __etTelemetry.effect("quietPrompt");
    await refreshFacadeContext().catch(() => {});
    const transcript = (Array.isArray(chat) ? chat : [])
        .map((row) => {
            const text = String(row?.mes || "").trim();
            if (!text) return "";
            const who = row.is_user ? "You" : (row.name || "Narrator");
            return `${who}: ${text}`;
        })
        .filter(Boolean)
        .join("\n\n");
    const instruction = typeof params === "string"
        ? params
        : String(params?.quietPrompt || params?.systemPrompt || "");
    const data = await postJson("/api/extensions/st-facade/quiet", {
        instruction: evaluateMacros(instruction),
        text: transcript || String(params?.prompt || params?.text || instruction),
    }).catch(() => ({ text: "" }));
    return String(data.text || "");
}

function _promptToText(prompt) {
    if (typeof prompt === "string") return prompt;
    if (!Array.isArray(prompt)) return String(prompt ?? "");
    return prompt.map((message) => {
        if (typeof message === "string") return message;
        const role = message?.role ? `${message.role}: ` : "";
        return role + String(message?.content ?? "");
    }).filter(Boolean).join("\n\n");
}

export class ConnectionManagerRequestService {
    static getAllowedTypes() {
        return { openai: "Chat Completion" };
    }

    static getSupportedProfiles() {
        return extension_settings.connectionManager?.profiles || [];
    }

    static getProfile(profileId) {
        const profiles = this.getSupportedProfiles();
        return profiles.find((profile) => profile.id === profileId) || profiles[0] || null;
    }

    static getProfileIcon() {
        return null;
    }

    static constructPrompt(prompt) {
        return prompt;
    }

    static async sendRequest(_profileId, prompt, _maxTokens, custom = {}) {
        const data = await postJson("/api/extensions/st-facade/quiet", {
            instruction: "",
            text: evaluateMacros(_promptToText(prompt)),
        }).catch(() => ({ text: "" }));
        const text = String(data.text || "");
        if (custom?.stream) {
            return async function* streamReply() {
                yield { text, content: text, delta: text };
            };
        }
        return { text, content: text };
    }
}

export async function generateRaw(params = {}) {
    __etTelemetry.effect("generateRaw");
    const instruction = String(params?.systemPrompt || params?.quietPrompt || "");
    const text = String(params?.prompt || params?.text || "");
    const data = await postJson("/api/extensions/st-facade/quiet", {
        instruction: evaluateMacros(instruction),
        text: evaluateMacros(text),
    }).catch(() => ({ text: "" }));
    return String(data.text || "");
}

export async function Generate(type = "normal") {
    return generateQuietPrompt({ quietPrompt: String(type || "normal") });
}

export let user_avatar = "user";
export const amount_gen = 256;
export const CONNECT_API_MAP = { openai: { selected: "openai" } };

export function messageFormatting(text) {
    return String(text ?? "");
}

export function createRawPrompt(text) {
    return { prompt: String(text ?? "") };
}

export function getCharacterCardFields() {
    const card = characters[Number(this_chid) || 0] || {};
    return {
        name: card.name || name2 || "",
        description: card.description || card.data?.description || "",
        personality: card.personality || card.data?.personality || "",
        scenario: card.scenario || card.data?.scenario || "",
        first_mes: card.first_mes || card.data?.first_mes || "",
        mes_example: card.mes_example || card.data?.mes_example || "",
        system_prompt: card.system_prompt || card.data?.system_prompt || "",
    };
}

export function getMaxContextSize() {
    return getMaxPromptTokens();
}

export function scrollChatToBottom() {
    if (typeof document === "undefined") return;
    const chatEl = document.getElementById("chat");
    if (chatEl) chatEl.scrollTop = chatEl.scrollHeight;
}

export async function copyText(value) {
    const text = String(value ?? "");
    try {
        if (typeof navigator !== "undefined" && navigator.clipboard?.writeText) {
            await navigator.clipboard.writeText(text);
            return true;
        }
    } catch {
        /* fall through */
    }
    return false;
}

export function download(content, filename, mime = "text/plain") {
    if (typeof document === "undefined") return;
    const blob = new Blob([content], { type: mime });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = String(filename || "download");
    document.body.appendChild(a);
    a.click();
    a.remove();
    URL.revokeObjectURL(url);
}

export async function parseJsonFile(file) {
    const text = typeof file?.text === "function" ? await file.text() : String(file ?? "");
    return JSON.parse(text);
}

export function stringToRange(value, min = 0, max = 0) {
    const text = String(value ?? "").trim();
    const m = text.match(/^(-?\d+)\s*[-:]\s*(-?\d+)$/);
    if (m) return { start: Number(m[1]), end: Number(m[2]) };
    const n = Number(text);
    if (Number.isFinite(n)) return { start: n, end: n };
    return { start: Number(min) || 0, end: Number(max) || 0 };
}

export function trimToEndSentence(value) {
    const text = String(value ?? "");
    const idx = Math.max(text.lastIndexOf("."), text.lastIndexOf("!"), text.lastIndexOf("?"));
    return idx >= 0 ? text.slice(0, idx + 1) : text;
}

export function toggleDrawer(el) {
    const node = el?.[0] || el;
    if (!node?.classList) return;
    const drawer = node.closest?.(".inline-drawer, .drawer") || node;
    drawer.classList.toggle("closed");
    drawer.classList.toggle("open", !drawer.classList.contains("closed"));
    const content = drawer.querySelector?.(".inline-drawer-content, .drawer-content");
    if (content) content.hidden = drawer.classList.contains("closed");
}

export class EventEmitter {
    constructor() {
        this._listeners = {};
    }
    on(type, handler) {
        if (typeof handler === "function") (this._listeners[type] ??= []).push(handler);
        return this;
    }
    off(type, handler) {
        const bag = this._listeners[type];
        if (!Array.isArray(bag)) return this;
        if (!handler) {
            this._listeners[type] = [];
            return this;
        }
        const idx = bag.indexOf(handler);
        if (idx >= 0) bag.splice(idx, 1);
        return this;
    }
    emit(type, ...args) {
        for (const handler of [...(this._listeners[type] || [])]) {
            try { handler(...args); } catch { /* ignore */ }
        }
        return this;
    }
    once(type, handler) {
        if (typeof handler !== "function") return this;
        const wrapped = (...args) => {
            this.off(type, wrapped);
            return handler(...args);
        };
        return this.on(type, wrapped);
    }
}

export function getRequestHeaders() {
    return { "Content-Type": "application/json" };
}

export function getCurrentChatId() {
    return "live";
}

export function activateSendButtons() {}
export function deactivateSendButtons() {}
export function getMaxPromptTokens() {
    return 4096;
}

export const extension_settings = {
    memory: { source: "main", promptInterval: 1 },
    vectors: {},
    regex: [],
    character_allowed_regex: [],
    expressions: { api: "none", showDefault: false, custom: [] },
    caption: {},
    translate: {},
    tts: {},
    variables: { global: globalVars },
    disabledExtensions: [],
    connectionManager: {
        selectedProfile: "elephanttavern",
        profiles: [{
            id: "elephanttavern",
            name: "ElephantTavern",
            api: "openai",
            model: "live",
        }],
    },
    randomizer: { controls: [], flairs: [] },
};

export function saveSettingsDebounced() {
    postJson("/api/extensions/st-facade/settings", { settings: extension_settings }).catch(() => {});
    postJson("/api/extensions/st-facade/notebook", { section: "settings", patch: extension_settings }).catch(() => {});
}

export const saveSettings = saveSettingsDebounced;

export async function saveChat() {
    const extras = (Array.isArray(chat) ? chat : []).map((m, idx) => ({
        index: idx,
        extra: m?.extra && typeof m.extra === "object" ? m.extra : {},
        swipe_id: m?.swipe_id ?? 0,
        swipes: Array.isArray(m?.swipes) ? m.swipes : undefined,
    }));
    await postJson("/api/extensions/st-facade/notebook", {
        section: "chat",
        patch: { st_extra: extras, chat_metadata },
    }).catch(() => {});
}

export const saveChatConditional = saveChat;
export const saveChatDebounced = saveChat;
export const saveMetadata = saveChat;
export const saveMetadataDebounced = saveSettingsDebounced;

export async function writeExtensionField(characterId, key, value) {
    __etTelemetry.effect("writeExtensionField");
    const idx = Number(characterId ?? this_chid) || 0;
    if (characters[idx]) {
        characters[idx].data ??= {};
        characters[idx].data.extensions ??= {};
        characters[idx].data.extensions[key] = value;
    }
    await postJson("/api/extensions/st-facade/card-field", {
        character_id: idx,
        key: String(key || ""),
        value,
    }).catch(() => {});
}

export const slash_commands = {};

export const SlashCommandParser = {
    commands: slash_commands,
    _commands: [],
    addCommandObject(command) {
        if (!command || !command.name) return;
        __etTelemetry.effect("slashCommand");
        this._commands.push(command);
        slash_commands[command.name] = command;
        if (Array.isArray(command.aliases)) {
            for (const alias of command.aliases) slash_commands[alias] = command;
        }
    },
};

export function registerSlashCommand(name, callback, aliases = [], helpString = "") {
    SlashCommandParser.addCommandObject({
        name,
        callback,
        aliases,
        helpString,
    });
}

function _fromProps(props) {
    return Object.assign({}, props || {});
}

export class SlashCommand {
    constructor(props = {}) {
        Object.assign(this, props);
    }
    static fromProps(props) {
        return new SlashCommand(props);
    }
}

export class SlashCommandArgument {
    constructor(description = "", typeList = [], isRequired = false, acceptsMultiple = false, defaultValue = "", enumList = []) {
        if (description && typeof description === "object") {
            Object.assign(this, description);
        } else {
            this.description = description;
            this.typeList = typeList;
            this.isRequired = isRequired;
            this.acceptsMultiple = acceptsMultiple;
            this.defaultValue = defaultValue;
            this.enumList = enumList;
        }
    }
    static fromProps(props) {
        return new SlashCommandArgument(props);
    }
}

export class SlashCommandNamedArgument extends SlashCommandArgument {
    constructor(name = "", description = "", typeList = [], isRequired = false, acceptsMultiple = false, defaultValue = "", enumList = []) {
        if (name && typeof name === "object") {
            super(name);
        } else {
            super(description, typeList, isRequired, acceptsMultiple, defaultValue, enumList);
            this.name = name;
        }
    }
    static fromProps(props) {
        return new SlashCommandNamedArgument(props);
    }
}

export class SlashCommandEnumValue {
    constructor(value = "", description = "", type = "enum", icon = "") {
        this.value = value;
        this.description = description;
        this.type = type;
        this.icon = icon;
    }
}

export class SlashCommandScope {}
export class SlashCommandClosure {}
export class SlashCommandAbortController {
    abort() {}
}

export const ARGUMENT_TYPE = {
    STRING: "string",
    NUMBER: "number",
    RANGE: "range",
    BOOLEAN: "boolean",
    VARIABLE_NAME: "varname",
    LIST: "list",
    DICTIONARY: "dictionary",
    CLOSURE: "closure",
    SUBCOMMAND: "subcommand",
    ANY: "any",
};

export const enumTypes = { enum: "enum", command: "command", variable: "variable", name: "name" };
export const enumIcons = new Proxy({}, { get: () => "" });
export const commonEnumProviders = new Proxy(
    {
        boolean: () => () => [],
        characters: () => () => [],
        worlds: () => () => [],
        messages: () => () => [],
    },
    {
        get(target, prop) {
            if (prop in target) return target[prop];
            return () => () => [];
        },
    }
);

export async function executeSlashCommandsWithOptions(text) {
    const raw = String(text || "").trim();
    if (!raw) return { pipe: "", isError: false, isAborted: false };
    const stages = raw.split("|").map((s) => s.trim()).filter(Boolean);
    let pipe = "";
    for (const stage of stages) {
        const withPipe = stage.replace(/\{\{pipe\}\}/gi, pipe);
        const body = withPipe.startsWith("/") ? withPipe.slice(1) : withPipe;
        const tokens = body.split(/\s+/);
        const cmdName = (tokens.shift() || "").toLowerCase();
        const namedArgs = { _scope: new SlashCommandScope(), _abortController: new SlashCommandAbortController() };
        const unnamedParts = [];
        for (const tok of tokens) {
            const eq = tok.indexOf("=");
            if (eq > 0 && /^[A-Za-z0-9_-]+$/.test(tok.slice(0, eq))) {
                namedArgs[tok.slice(0, eq)] = tok.slice(eq + 1);
            } else {
                unnamedParts.push(tok);
            }
        }
        const unnamed = unnamedParts.length ? unnamedParts.join(" ") : pipe;
        if (cmdName === "echo" || cmdName === "pass") {
            pipe = String(unnamed || "");
            continue;
        }
        if (cmdName === "setvar") {
            const k = namedArgs.key || unnamedParts[0] || "";
            const v = namedArgs.value ?? unnamedParts.slice(1).join(" ");
            if (k) localVars[k] = v;
            pipe = String(v ?? "");
            continue;
        }
        if (cmdName === "getvar") {
            const k = namedArgs.key || unnamed;
            pipe = String(localVars[k] ?? "");
            continue;
        }
        const hit = slash_commands[cmdName] || SlashCommandParser._commands.find((c) => c.name === cmdName);
        if (hit && typeof hit.callback === "function") {
            const res = await hit.callback(namedArgs, String(unnamed ?? ""));
            pipe = res == null ? "" : String(res);
        }
    }
    return { pipe, isError: false, isAborted: false };
}

export const executeSlashCommands = executeSlashCommandsWithOptions;

export function getStringHash(value) {
    let hash = 0;
    const text = String(value ?? "");
    for (let i = 0; i < text.length; i += 1) hash = (hash * 31 + text.charCodeAt(i)) | 0;
    return String(hash);
}

export function debounce(fn) {
    return (...args) => fn(...args);
}

export function throttle(fn) {
    return (...args) => fn(...args);
}

export function delay(ms) {
    return new Promise((resolve) => setTimeout(resolve, Math.min(Number(ms) || 0, 50)));
}

export async function waitUntilCondition(predicate) {
    if (typeof predicate === "function") {
        try { predicate(); } catch {}
    }
}

export function extractAllWords(value) {
    return String(value ?? "").split(/\s+/).filter(Boolean);
}

export function isTrueBoolean(value) {
    return value === true || String(value).toLowerCase().trim() === "true" || value === "1";
}

export function isFalseBoolean(value) {
    return value === false || String(value).toLowerCase().trim() === "false" || value === "0" || value === 0;
}

export function splitRecursive(input, ...separators) {
    const flat = separators.flat().filter((sep) => sep != null && sep !== "");
    let parts = [String(input ?? "")];
    for (const sep of flat) {
        parts = parts.flatMap((part) => String(part).split(String(sep)));
    }
    return parts.map((part) => part.trim()).filter(Boolean);
}

export function getBase64Async(file) {
    if (typeof file === "string") {
        try { return Promise.resolve(btoa(unescape(encodeURIComponent(file)))); }
        catch { return Promise.resolve(""); }
    }
    if (typeof FileReader !== "undefined" && file && typeof file.size === "number") {
        return new Promise((resolve) => {
            const reader = new FileReader();
            reader.onload = () => resolve(String(reader.result || ""));
            reader.onerror = () => resolve("");
            reader.readAsDataURL(file);
        });
    }
    return Promise.resolve("");
}

export function t(strings, ...values) {
    if (Array.isArray(strings)) {
        return strings.reduce((acc, part, index) => acc + String(part ?? "") + (index < values.length ? String(values[index] ?? "") : ""), "");
    }
    return String(strings ?? "");
}

export const translate = t;

export const SECRET_KEYS = new Proxy({}, {
    get(target, prop) {
        if (typeof prop === "symbol") return target[prop];
        if (prop in target) return target[prop];
        return "";
    },
});

export const secret_state = {};

export function findSecret() { return ""; }
export function readSecretState() { return secret_state; }
export function writeSecret() {}
export function deleteSecret() {}
export function canViewSecrets() { return false; }

export function uuidv4() {
    return "xxxxxxxx-xxxx-4xxx-yxxx-xxxxxxxxxxxx".replace(/[xy]/g, (c) => {
        const r = (Math.random() * 16) | 0;
        return (c === "x" ? r : (r & 0x3) | 0x8).toString(16);
    });
}

export function escapeRegex(str) {
    return String(str ?? "").replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
}

export function unescapeRegex(str) {
    return String(str ?? "");
}

export function onlyUnique(value, index, array) {
    return array.indexOf(value) === index;
}

export function equalsIgnoreCaseAndAccents(a, b) {
    return String(a ?? "").toLowerCase() === String(b ?? "").toLowerCase();
}

export function getCharaFilename(chid) {
    const c = characters[Number(chid ?? this_chid) || 0];
    return String(c?.avatar || c?.name || "character");
}

export function parseRegexFromString(input) {
    const str = String(input ?? "");
    const m = str.match(/^\/([\s\S]+)\/([gimsuy]*)$/);
    try {
        return m ? new RegExp(m[1], m[2]) : new RegExp(str);
    } catch {
        return new RegExp("");
    }
}

export const power_user = {
    experimental_macro_engine: false,
    console_log_prompts: false,
    prefer_character_prompt: true,
    prefer_character_jailbreak: true,
};

const MOVING_UI_KEY = "et-st-moving-ui";

function _movingNode(el) {
    return el?.[0] || el || null;
}

export function loadMovingUIState() {
    if (typeof document === "undefined") return;
    try {
        const raw = JSON.parse(localStorage.getItem(MOVING_UI_KEY) || "{}");
        if (!raw || typeof raw !== "object") return;
        for (const [id, pos] of Object.entries(raw)) {
            const node = document.getElementById(id);
            if (!node || !pos || typeof pos !== "object") continue;
            node.style.position = node.style.position || "absolute";
            if (pos.top != null) node.style.top = typeof pos.top === "number" ? `${pos.top}px` : String(pos.top);
            if (pos.left != null) node.style.left = typeof pos.left === "number" ? `${pos.left}px` : String(pos.left);
        }
    } catch {
        /* ignore broken layout cache */
    }
}

export function dragElement(el) {
    const node = _movingNode(el);
    if (!node || typeof node.addEventListener !== "function") return;
    if (node.dataset?.etStDraggable === "1") {
        loadMovingUIState();
        return;
    }
    if (node.dataset) node.dataset.etStDraggable = "1";
    const host = typeof document !== "undefined" ? document.getElementById("movingDivs") : null;
    if (host && node.parentElement !== host) host.appendChild(node);
    node.style.position = node.style.position || "absolute";
    if (!node.style.left) node.style.left = "1.5rem";
    if (!node.style.top) node.style.top = "5rem";
    loadMovingUIState();
    const handle = node.querySelector?.(".drag-grabber, .dragHandle, .inline-drawer-header, header") || node;
    let dragging = false;
    let sx = 0;
    let sy = 0;
    let ox = 0;
    let oy = 0;
    handle.addEventListener("pointerdown", (ev) => {
        if (ev.button != null && ev.button !== 0) return;
        dragging = true;
        sx = ev.clientX;
        sy = ev.clientY;
        const rect = node.getBoundingClientRect?.() || { left: 0, top: 0 };
        ox = rect.left;
        oy = rect.top;
        handle.setPointerCapture?.(ev.pointerId);
        ev.preventDefault?.();
    });
    handle.addEventListener("pointermove", (ev) => {
        if (!dragging) return;
        node.style.left = `${ox + ev.clientX - sx}px`;
        node.style.top = `${oy + ev.clientY - sy}px`;
    });
    const stop = () => {
        if (!dragging) return;
        dragging = false;
        if (!node.id) return;
        try {
            const raw = JSON.parse(localStorage.getItem(MOVING_UI_KEY) || "{}");
            raw[node.id] = { top: node.style.top, left: node.style.left };
            localStorage.setItem(MOVING_UI_KEY, JSON.stringify(raw));
        } catch {
            /* ignore */
        }
    };
    handle.addEventListener("pointerup", stop);
    handle.addEventListener("pointercancel", stop);
}

export function openGroupById() {}
export const openGroupId = openGroupById;

export const tokenizers = { GPT2: "gpt2", OPENAI: "openai", NONE: "none" };
export function getTextTokens(tokenizer, text) {
    void tokenizer;
    return String(text ?? "").split(/\s+/).filter(Boolean).map((_, i) => i);
}
export function getTokenCount(text) {
    return Math.ceil(String(text ?? "").length / 4);
}
export async function getTokenCountAsync(text) {
    return getTokenCount(text);
}

export const debounce_timeout = { relaxed: 100, short: 50, standard: 75, extended: 200 };
export function removeReasoningFromString(value) {
    return String(value ?? "");
}

export async function countWebLlmTokens() { return 0; }
export async function generateWebLlmChatPrompt() { return ""; }
export async function getWebLlmContextSize() { return 0; }
export function isWebLlmSupported() { return false; }

export const POPUP_TYPE = { TEXT: 1, CONFIRM: 2, INPUT: 3, DISPLAY: 4, CROP: 5 };
export const POPUP_RESULT = { AFFIRMATIVE: 1, NEGATIVE: 0, CANCELLED: null };

function _popupNode(content) {
    if (typeof document === "undefined") return null;
    if (content == null) return document.createTextNode("");
    if (typeof content === "string") {
        const wrap = document.createElement("div");
        wrap.innerHTML = content;
        return wrap;
    }
    if (content?.[0]) return content[0];
    if (typeof content === "object" && content.nodeType) return content;
    const wrap = document.createElement("div");
    wrap.textContent = String(content);
    return wrap;
}

export function fixToastrForDialogs() {}

export function getTopmostModalLayer() {
    if (typeof document === "undefined") return null;
    return document.querySelector(".et-st-popup-overlay:last-of-type") || document.body;
}

export class Popup {
    constructor(content, type = POPUP_TYPE.TEXT, inputValue = "", options = {}) {
        this.content = content;
        this.type = type;
        this.value = inputValue;
        this.options = options || {};
        this.result = undefined;
        this.dlg = null;
        this._finish = null;
    }

    async show() {
        if (typeof document === "undefined" || !document.body) {
            this.result = this.type === POPUP_TYPE.INPUT ? (this.value || "") : POPUP_RESULT.AFFIRMATIVE;
            return this.result;
        }
        return new Promise((resolve) => {
            const overlay = document.createElement("div");
            overlay.className = "et-st-popup-overlay";
            overlay.setAttribute("role", "dialog");
            overlay.setAttribute("aria-modal", "true");
            const box = document.createElement("div");
            box.className = "et-st-popup";
            const body = document.createElement("div");
            body.className = "et-st-popup__body";
            const node = _popupNode(this.content);
            if (node) body.appendChild(node);
            let inputEl = null;
            if (this.type === POPUP_TYPE.INPUT) {
                inputEl = document.createElement("input");
                inputEl.type = "text";
                inputEl.className = "et-st-popup__input";
                inputEl.value = String(this.value ?? "");
                body.appendChild(inputEl);
            }
            const actions = document.createElement("div");
            actions.className = "et-st-popup__actions";
            const okLabel = this.options.okButton || this.options.okButtonText || "OK";
            const cancelLabel = this.options.cancelButton || this.options.cancelButtonText || "Cancel";
            const showCancel = this.type === POPUP_TYPE.CONFIRM
                || this.type === POPUP_TYPE.INPUT
                || Boolean(this.options.cancelButton);
            const finish = (result) => {
                if (!overlay.isConnected) return;
                overlay.remove();
                this.result = result;
                this._finish = null;
                if (this.type === POPUP_TYPE.INPUT) {
                    resolve(result === POPUP_RESULT.AFFIRMATIVE ? (inputEl?.value ?? this.value ?? "") : result);
                } else {
                    resolve(result);
                }
            };
            this._finish = finish;
            const ok = document.createElement("button");
            ok.type = "button";
            ok.className = "et-st-popup__ok";
            ok.textContent = String(okLabel);
            ok.addEventListener("click", () => finish(POPUP_RESULT.AFFIRMATIVE));
            actions.appendChild(ok);
            if (showCancel) {
                const cancel = document.createElement("button");
                cancel.type = "button";
                cancel.className = "et-st-popup__cancel";
                cancel.textContent = String(cancelLabel);
                cancel.addEventListener("click", () => finish(POPUP_RESULT.NEGATIVE));
                actions.appendChild(cancel);
            }
            overlay.addEventListener("click", (ev) => {
                if (ev.target === overlay) finish(POPUP_RESULT.CANCELLED);
            });
            overlay.addEventListener("keydown", (ev) => {
                if (ev.key === "Escape") {
                    ev.preventDefault();
                    finish(POPUP_RESULT.CANCELLED);
                }
                if (ev.key === "Enter" && this.type === POPUP_TYPE.INPUT) {
                    ev.preventDefault();
                    finish(POPUP_RESULT.AFFIRMATIVE);
                }
            });
            box.appendChild(body);
            if (this.type !== POPUP_TYPE.DISPLAY && this.type !== POPUP_TYPE.CROP) {
                box.appendChild(actions);
            }
            overlay.appendChild(box);
            document.body.appendChild(overlay);
            this.dlg = overlay;
            (inputEl || ok).focus?.();
        });
    }

    complete(result = POPUP_RESULT.AFFIRMATIVE) {
        if (typeof this._finish === "function") this._finish(result);
        else this.result = result;
    }
}

Popup.show = {
    text(content, inputValue = "", options = {}) {
        return new Popup(content, POPUP_TYPE.TEXT, inputValue, options).show();
    },
    async confirm(title, text = "", options = {}) {
        const content = text
            ? `<strong>${String(title ?? "")}</strong><p>${String(text)}</p>`
            : String(title ?? "");
        const result = await new Popup(content, POPUP_TYPE.CONFIRM, "", options).show();
        return result === POPUP_RESULT.AFFIRMATIVE;
    },
    async input(title, defaultValue = "", options = {}) {
        const result = await new Popup(String(title ?? ""), POPUP_TYPE.INPUT, defaultValue, options).show();
        if (result === POPUP_RESULT.NEGATIVE || result === POPUP_RESULT.CANCELLED) return false;
        return result;
    },
};

export async function callGenericPopup(content, type = POPUP_TYPE.TEXT, inputValue = "", options = {}) {
    const popup = new Popup(content, type, inputValue, options);
    return popup.show();
}

export const callPopup = callGenericPopup;

export const world_info = { globalSelect: [], include_names: true };
export let world_names = [];

export async function loadWorldInfo(name) {
    const res = await fetch(`/api/extensions/st-facade/world-info?name=${encodeURIComponent(String(name || ""))}`).catch(() => null);
    if (!res || !res.ok) return { entries: {} };
    return res.json().catch(() => ({ entries: {} }));
}

export async function getSortedEntries() {
    const data = await loadWorldInfo("");
    const entries = data?.entries && typeof data.entries === "object" ? Object.values(data.entries) : [];
    return entries;
}

export async function saveWorldInfo(name, data) {
    __etTelemetry.miss("scripts/world-info.js::saveWorldInfo");
    void name;
    void data;
    return false;
}

export function createWorldInfoEntry(_name, data) {
    __etTelemetry.miss("scripts/world-info.js::createWorldInfoEntry");
    const uid = Date.now();
    const entry = { uid, key: [], keysecondary: [], comment: "", content: "", disable: false };
    if (data && typeof data.entries === "object") data.entries[uid] = entry;
    return entry;
}

export async function deleteWorldInfoEntry() {
    __etTelemetry.miss("scripts/world-info.js::deleteWorldInfoEntry");
    return false;
}

export async function getWorldInfoPrompt() {
    const entries = await getSortedEntries();
    return {
        worldInfoString: entries.map((e) => e.content || "").filter(Boolean).join("\n"),
        worldInfoBefore: "",
        worldInfoAfter: "",
        worldInfoExamples: [],
        worldInfoDepth: [],
    };
}

export const regex_placement = {
    USER_INPUT: 1,
    AI_OUTPUT: 2,
    SLASH_COMMAND: 3,
    WORLD_INFO: 5,
    REASONING: 6,
};

export function getRegexedString(rawString) {
    return String(rawString ?? "");
}

export const system_message_types = { GENERIC: "generic", NARRATOR: "narrator", COMMENT: "comment" };
export const system_messages = {};
export function sendSystemMessage(_type, text) {
    if (text) toastr.info(String(text));
}
export function addOneMessage(mes) {
    if (mes && typeof mes === "object") chat.push(mes);
}
export async function reloadCurrentChat() {
    await refreshFacadeContext();
}
export function clearChat() {}
export async function deleteLastMessage() {
    chat.pop();
}

export function LoadLocal(key) {
    try { return localStorage.getItem(String(key)); } catch { return null; }
}
export function SaveLocal(key, value) {
    try { localStorage.setItem(String(key), String(value)); } catch {}
}
export function LoadLocalBool(key) {
    return isTrueBoolean(LoadLocal(key));
}

const SKELETON_IDS = [
    "extensions_settings",
    "extensions_settings2",
    "extensionsMenu",
    "summarize_container",
    "vectors_container",
    "regex_container",
    "qr--settings",
    "send_textarea",
    "send_but",
    "top-bar",
    "top-settings-holder",
    "user-settings-block",
    "rm_extensions_block",
];

function bindHostChrome() {
    if (typeof document === "undefined" || document.documentElement.dataset.etStChrome === "1") return;
    document.documentElement.dataset.etStChrome = "1";
    document.addEventListener("click", (ev) => {
        const toggle = ev.target?.closest?.(".inline-drawer-toggle, .drawer-toggle");
        if (!toggle) return;
        const drawer = toggle.closest(".inline-drawer, .drawer");
        if (!drawer) return;
        toggleDrawer(drawer);
    });
    loadMovingUIState();
}

function ensureMountRoot() {
    if (typeof document === "undefined") return null;
    bindHostChrome();
    let root = document.getElementById(MOUNT_ID);
    if (!root && document.body && typeof document.createElement === "function") {
        root = document.createElement("div");
        root.id = MOUNT_ID;
        document.body.appendChild?.(root);
    }
    if (root && typeof root.querySelector === "function" && !root.__etSkeletonReady) {
        root.__etSkeletonReady = true;
        for (const id of SKELETON_IDS) {
            if (!document.getElementById(id) && typeof root.insertAdjacentHTML === "function") {
                const tag = id === "send_textarea" ? "textarea" : "div";
                const hiddenAttr = ["send_textarea", "send_but", "top-bar", "top-settings-holder", "user-settings-block"].includes(id)
                    ? " hidden"
                    : "";
                root.insertAdjacentHTML("beforeend", `<${tag} id="${id}"${hiddenAttr}></${tag}>`);
            }
        }
    }
    return root;
}

function handlerBag(node) {
    if (!node.__etHandlers) node.__etHandlers = {};
    return node.__etHandlers;
}

const jqFn = {};

function _insertAdjacent(node, where, child) {
    if (!node) return;
    if (typeof child === "string") node.insertAdjacentHTML?.(where, child);
    else if (child?.[0]) {
        if (where === "beforeend") node.append?.(child[0]);
        else if (where === "afterbegin") node.prepend?.(child[0]);
        else if (where === "afterend") node.after?.(child[0]);
        else if (where === "beforebegin") node.before?.(child[0]);
    } else if (child) {
        if (where === "beforeend") node.append?.(child);
        else if (where === "afterbegin") node.prepend?.(child);
        else if (where === "afterend") node.after?.(child);
        else if (where === "beforebegin") node.before?.(child);
    }
}

function chain(nodes) {
    const list = (Array.isArray(nodes) ? nodes : [nodes]).filter(Boolean);
    const api = Object.assign(Object.create(jqFn), {
        length: list.length,
        0: list[0],
        get(idx) {
            return idx == null ? list : list[idx];
        },
        first() {
            return chain(list[0] ? [list[0]] : []);
        },
        last() {
            return chain(list.length ? [list[list.length - 1]] : []);
        },
        eq(idx) {
            return chain(list[idx] ? [list[idx]] : []);
        },
        append(child) {
            const node = list[0];
            if (!node) return api;
            if (typeof child === "string") node.insertAdjacentHTML?.("beforeend", child);
            else if (child?.[0]) node.append?.(child[0]);
            else if (child) node.append?.(child);
            return api;
        },
        prepend(child) {
            const node = list[0];
            if (!node) return api;
            if (typeof child === "string") node.insertAdjacentHTML?.("afterbegin", child);
            else if (child?.[0]) node.prepend?.(child[0]);
            else if (child) node.prepend?.(child);
            return api;
        },
        remove() {
            for (const node of list) node.remove?.();
            return api;
        },
        on(type, selectorOrHandler, maybeHandler) {
            const delegated = typeof selectorOrHandler === "string";
            const handler = delegated ? maybeHandler : selectorOrHandler;
            if (typeof type !== "string" || typeof handler !== "function") return api;
            for (const etype of type.split(/\s+/).filter(Boolean)) {
                for (const node of list) {
                    const wrapped = delegated
                        ? function (ev) {
                            const match = ev.target?.closest?.(selectorOrHandler);
                            if (match && (node === match || node.contains?.(match))) {
                                handler.call(match, ev);
                            }
                        }
                        : handler;
                    const bag = handlerBag(node);
                    (bag[etype] ??= []).push(wrapped);
                    node.addEventListener?.(etype, wrapped);
                }
            }
            return api;
        },
        off(type) {
            if (!type) return api;
            for (const etype of String(type).split(/\s+/).filter(Boolean)) {
                for (const node of list) {
                    const bag = handlerBag(node);
                    for (const handler of bag[etype] || []) node.removeEventListener?.(etype, handler);
                    bag[etype] = [];
                }
            }
            return api;
        },
        trigger(type) {
            if (typeof type !== "string") return api;
            for (const node of list) {
                if (typeof Event === "function") node.dispatchEvent?.(new Event(type, { bubbles: true }));
            }
            return api;
        },
        val(value) {
            const node = list[0];
            if (arguments.length === 0) return node ? (node.value ?? node.textContent ?? "") : "";
            for (const item of list) {
                if ("value" in item) item.value = value;
                else item.textContent = value == null ? "" : String(value);
            }
            return api;
        },
        prop(name, value) {
            const node = list[0];
            if (arguments.length < 2) return node ? node[name] : undefined;
            for (const item of list) item[name] = value;
            return api;
        },
        text(value) {
            const node = list[0];
            if (arguments.length === 0) return node ? (node.textContent || "") : "";
            for (const item of list) item.textContent = value == null ? "" : String(value);
            return api;
        },
        html(value) {
            const node = list[0];
            if (arguments.length === 0) return node ? (node.innerHTML || "") : "";
            for (const item of list) item.innerHTML = value == null ? "" : String(value);
            return api;
        },
        find(sel) {
            const found = [];
            for (const node of list) {
                if (typeof node.querySelectorAll === "function") {
                    found.push(...node.querySelectorAll(sel));
                }
            }
            return chain(found);
        },
        closest(sel) {
            const found = list.map((n) => n.closest?.(sel)).filter(Boolean);
            return chain(found);
        },
        parent() {
            return chain(list.map((n) => n.parentElement).filter(Boolean));
        },
        children() {
            const out = [];
            for (const n of list) if (n.children) out.push(...n.children);
            return chain(out);
        },
        each(fn) {
            if (typeof fn === "function") list.forEach((node, index) => fn.call(node, index, node));
            return api;
        },
        map(fn) {
            const mapped = typeof fn === "function" ? list.map((node, index) => fn.call(node, index, node)) : [];
            return { get: () => mapped, toArray: () => mapped };
        },
        toArray() {
            return [...list];
        },
        toggle(show) {
            for (const node of list) {
                node.hidden = show === undefined ? !node.hidden : show === false;
            }
            return api;
        },
        show() {
            return api.toggle(true);
        },
        hide() {
            return api.toggle(false);
        },
        addClass(cls) {
            for (const node of list) {
                for (const c of String(cls || "").split(/\s+/).filter(Boolean)) node.classList?.add(c);
            }
            return api;
        },
        removeClass(cls) {
            for (const node of list) {
                for (const c of String(cls || "").split(/\s+/).filter(Boolean)) node.classList?.remove(c);
            }
            return api;
        },
        toggleClass(cls, force) {
            for (const node of list) {
                for (const c of String(cls || "").split(/\s+/).filter(Boolean)) node.classList?.toggle(c, force);
            }
            return api;
        },
        hasClass(cls) {
            return Boolean(list[0]?.classList?.contains?.(cls));
        },
        css(name, value) {
            if (typeof name === "object" && name) {
                for (const [key, val] of Object.entries(name)) {
                    for (const item of list) {
                        if (item?.style) item.style[key] = val;
                    }
                }
                return api;
            }
            if (arguments.length < 2) {
                const node = list[0];
                if (!node) return undefined;
                if (node.style && node.style[name]) return node.style[name];
                if (typeof getComputedStyle === "function") return getComputedStyle(node)[name];
                return "";
            }
            for (const item of list) {
                if (item?.style) item.style[name] = value;
            }
            return api;
        },
        after(child) {
            _insertAdjacent(list[0], "afterend", child);
            return api;
        },
        before(child) {
            _insertAdjacent(list[0], "beforebegin", child);
            return api;
        },
        insertAfter(target) {
            const dest = typeof target === "string"
                ? (typeof document !== "undefined" ? document.querySelector(target) : null)
                : (target?.[0] || target);
            for (const node of list) dest?.after?.(node);
            return api;
        },
        insertBefore(target) {
            const dest = typeof target === "string"
                ? (typeof document !== "undefined" ? document.querySelector(target) : null)
                : (target?.[0] || target);
            for (const node of list) dest?.before?.(node);
            return api;
        },
        appendTo(target) {
            const dest = typeof target === "string"
                ? (typeof document !== "undefined" ? document.querySelector(target) : null)
                : (target?.[0] || target);
            for (const node of list) dest?.append?.(node);
            return api;
        },
        prependTo(target) {
            const dest = typeof target === "string"
                ? (typeof document !== "undefined" ? document.querySelector(target) : null)
                : (target?.[0] || target);
            for (const node of list) dest?.prepend?.(node);
            return api;
        },
        width(value) {
            if (arguments.length) {
                for (const node of list) {
                    if (node?.style) node.style.width = typeof value === "number" ? `${value}px` : value;
                }
                return api;
            }
            const node = list[0];
            return node?.getBoundingClientRect?.().width ?? node?.offsetWidth ?? 0;
        },
        height(value) {
            if (arguments.length) {
                for (const node of list) {
                    if (node?.style) node.style.height = typeof value === "number" ? `${value}px` : value;
                }
                return api;
            }
            const node = list[0];
            return node?.getBoundingClientRect?.().height ?? node?.offsetHeight ?? 0;
        },
        outerWidth() {
            return list[0]?.getBoundingClientRect?.().width ?? list[0]?.offsetWidth ?? 0;
        },
        outerHeight() {
            return list[0]?.getBoundingClientRect?.().height ?? list[0]?.offsetHeight ?? 0;
        },
        offset() {
            const node = list[0];
            if (!node?.getBoundingClientRect) return { top: 0, left: 0 };
            const rect = node.getBoundingClientRect();
            const scrollX = typeof window !== "undefined" ? window.scrollX || 0 : 0;
            const scrollY = typeof window !== "undefined" ? window.scrollY || 0 : 0;
            return { top: rect.top + scrollY, left: rect.left + scrollX };
        },
        position() {
            const node = list[0];
            return { top: node?.offsetTop ?? 0, left: node?.offsetLeft ?? 0 };
        },
        is(sel) {
            const node = list[0];
            if (!node) return false;
            if (sel === ":visible") return Boolean(node.offsetParent !== null || node === document?.body);
            if (sel === ":hidden") return !api.is(":visible");
            return Boolean(node.matches?.(sel));
        },
        attr(name, value) {
            const node = list[0];
            if (arguments.length < 2) return node ? node.getAttribute?.(name) : null;
            for (const item of list) item.setAttribute?.(name, value);
            return api;
        },
        removeAttr(name) {
            for (const item of list) item.removeAttribute?.(name);
            return api;
        },
        data(key, value) {
            const node = list[0];
            if (!node) return undefined;
            node.dataset ??= {};
            if (arguments.length < 2) return node.dataset[key];
            for (const item of list) {
                item.dataset ??= {};
                item.dataset[key] = value;
            }
            return api;
        },
        click(handler) {
            if (typeof handler === "function") return api.on("click", handler);
            list[0]?.click?.();
            return api;
        },
        change(handler) {
            if (typeof handler === "function") return api.on("change", handler);
            return api.trigger("change");
        },
        empty() {
            for (const node of list) node.replaceChildren?.();
            return api;
        },
        slideToggle() { return api; },
        slideUp() { return api; },
        slideDown() { return api; },
        fadeIn() { return api; },
        fadeOut() { return api; },
    });
    return new Proxy(api, {
        get(target, prop) {
            if (prop in target) return target[prop];
            if (prop === "then" || prop === Symbol.toPrimitive) return undefined;
            if (prop === Symbol.iterator) return list[Symbol.iterator].bind(list);
            return () => api;
        },
    });
}

const SELECTOR_ALIASES = {
    "#sheld": "#sheld, .play-main-column",
    "#chat": "#chat, .scroll-host",
    "#send_form": "#form_sheld, .input-form",
    "#form_sheld": "#form_sheld, .input-form",
};

function miniDollar(selector, context) {
    if (typeof selector === "function") {
        try { selector(); } catch {}
        return chain([]);
    }
    if (!selector) return chain([]);
    if (typeof selector !== "string") {
        if (Array.isArray(selector)) return chain(selector);
        if (selector?.[0]) return selector;
        return chain([selector]);
    }
    const root = ensureMountRoot();
    const rawTrimmed = selector.trim();
    const trimmed = SELECTOR_ALIASES[rawTrimmed] || rawTrimmed;
    if (trimmed.startsWith("<") && trimmed.endsWith(">") && typeof document !== "undefined") {
        const wrapper = document.createElement("div");
        wrapper.innerHTML = trimmed;
        return chain(wrapper.children ? [...wrapper.children] : [wrapper]);
    }
    if (trimmed === MOUNT_ID || trimmed === `#${MOUNT_ID}`) return chain(root ? [root] : []);
    const scope = context?.[0] || context || root || (typeof document !== "undefined" ? document : null);
    if (!scope || typeof scope.querySelectorAll !== "function") return chain([]);
    try {
        if (!context && typeof document !== "undefined" && typeof document.querySelectorAll === "function") {
            const docHits = [...document.querySelectorAll(trimmed)];
            if (docHits.length) return chain(docHits);
        }
        const insideMount = root && typeof root.querySelectorAll === "function" ? [...root.querySelectorAll(trimmed)] : [];
        if (insideMount.length) return chain(insideMount);
    } catch {}
    return chain([]);
}

miniDollar.ajax = async function (opts = {}) {
    const url = opts.url || "";
    const method = opts.type || opts.method || "GET";
    const res = await fetch(url, {
        method,
        headers: opts.headers || { "Content-Type": "application/json" },
        body: opts.data ? (typeof opts.data === "string" ? opts.data : JSON.stringify(opts.data)) : undefined,
    });
    const out = await res.json().catch(() => ({}));
    opts.success?.(out);
    return out;
};

miniDollar.get = async (url) => {
    const res = await fetch(url);
    return res.text();
};

miniDollar.getJSON = async (url) => {
    const res = await fetch(url);
    return res.json().catch(() => ({}));
};

miniDollar.post = async (url, data) => miniDollar.ajax({ url, method: "POST", data });
miniDollar.extend = Object.assign;
miniDollar.fn = jqFn;

const _jqGlobal = typeof globalThis !== "undefined" && typeof globalThis.jQuery === "function"
    ? globalThis.jQuery
    : null;

function hostDollar(selector, context) {
    if (_jqGlobal) {
        if (typeof selector === "string") {
            const key = selector.trim();
            if (SELECTOR_ALIASES[key]) selector = SELECTOR_ALIASES[key];
        }
        return _jqGlobal(selector, context);
    }
    return miniDollar(selector, context);
}

if (_jqGlobal) {
    Object.assign(hostDollar, _jqGlobal);
    hostDollar.fn = _jqGlobal.fn;
} else {
    Object.assign(hostDollar, miniDollar);
    hostDollar.fn = jqFn;
}

export const $ = hostDollar;
export const jQuery = hostDollar;

export const toastr = {
    info() { return {}; },
    warning() { return {}; },
    error() { return {}; },
    success() { return {}; },
    clear() {},
};

registerSlashCommand("echo", (args, text) => {
    const severity = String(args?.severity || "info");
    const fn = toastr[severity] || toastr.info;
    try { fn(String(text ?? "")); } catch { /* toast is advisory */ }
    return String(text ?? "");
});

export const DOMPurify = {
    sanitize(html) {
        return String(html ?? "").replace(/<script\b[^>]*>[\s\S]*?<\/script>/gi, "");
    },
};

export const Handlebars = {
    compile(tpl) {
        const raw = String(tpl ?? "");
        return (data = {}) => raw.replace(/\{\{\s*([A-Za-z0-9_.$]+)\s*\}\}/g, (_, k) => String(data?.[k] ?? ""));
    },
    registerHelper() {},
    registerPartial() {},
};

export function moment(input) {
    const d = input ? new Date(input) : new Date();
    return {
        format: () => d.toISOString(),
        valueOf: () => d.getTime(),
        unix: () => Math.floor(d.getTime() / 1000),
        fromNow: () => "just now",
        isValid: () => !Number.isNaN(d.getTime()),
        toDate: () => d,
    };
}

export const showdown = {
    Converter: class Converter {
        makeHtml(md) { return String(md ?? ""); }
    },
    extension() {},
};

export const lodash = {
    debounce,
    throttle,
    cloneDeep: (v) => {
        try { return structuredClone(v); } catch { return jsonClone(v); }
    },
    isEqual: (a, b) => JSON.stringify(a) === JSON.stringify(b),
    uniq: (arr) => [...new Set(Array.isArray(arr) ? arr : [])],
    get: (obj, pathStr, defVal) => {
        const parts = String(pathStr || "").split(".");
        let cur = obj;
        for (const p of parts) {
            if (cur == null) return defVal;
            cur = cur[p];
        }
        return cur === undefined ? defVal : cur;
    },
    set: (obj, pathStr, val) => {
        if (!obj || typeof obj !== "object") return obj;
        const parts = String(pathStr || "").split(".");
        let cur = obj;
        for (let i = 0; i < parts.length - 1; i += 1) {
            cur[parts[i]] ??= {};
            cur = cur[parts[i]];
        }
        cur[parts[parts.length - 1]] = val;
        return obj;
    },
    merge: Object.assign,
};

export const _ = lodash;

export class Fuse {
    constructor(list = []) {
        this.list = Array.isArray(list) ? list : [];
    }
    search(q) {
        const needle = String(q || "").toLowerCase();
        return this.list.filter((item) => JSON.stringify(item).toLowerCase().includes(needle)).map((item, refIndex) => ({ item, refIndex }));
    }
}

export const localforage = {
    async getItem(k) { return LoadLocal(k); },
    async setItem(k, v) { SaveLocal(k, v); return v; },
    async removeItem(k) { try { localStorage.removeItem(k); } catch {} },
    createInstance() { return this; },
};

export const Popper = {
    createPopper: () => ({ update() {}, destroy() {} }),
};

export async function renderExtensionTemplateAsync(extensionName, templateId, templateData = {}) {
    ensureMountRoot();
    const rawName = String(extensionName || "").replace(/^\/+|\/+$/g, "");
    const cleanId = String(templateId || "settings").replace(/\.html$/i, "");
    const urls = [
        `/scripts/extensions/${rawName}/${cleanId}.html`,
        `/scripts/extensions/third-party/${rawName.replace(/^third-party\//, "")}/${cleanId}.html`,
    ];
    for (const url of urls) {
        const response = await fetch(url).catch(() => null);
        if (response && response.ok) {
            const html = await response.text();
            return Handlebars.compile(html)(templateData);
        }
    }
    return "";
}

export function renderExtensionTemplate(extensionName, templateId, templateData = {}) {
    void extensionName;
    void templateId;
    void templateData;
    return "";
}

export function getApiUrl() {
    return "";
}

export async function doExtrasFetch() {
    throw new Error("SillyTavern Extras is not available");
}

export const modules = [];

export class ModuleWorkerWrapper {
    constructor(fn) {
        this.fn = fn;
    }
    async update(...args) {
        if (typeof this.fn === "function") return this.fn(...args);
    }
}

export function openThirdPartyExtensionMenu() {}

const registeredInterceptors = new Set();

export function registerExtensionInterceptor(fnName) {
    if (fnName && typeof fnName === "string") {
        registeredInterceptors.add(fnName);
    }
}

export async function runGenerationInterceptors(chatArr = chat, contextSize = 4096, type = "normal") {
    let aborted = false;
    const abort = () => { aborted = true; };
    for (const fnName of registeredInterceptors) {
        const fn = globalThis[fnName];
        if (typeof fn !== "function") continue;
        __etTelemetry.effect("generate_interceptor");
        await Promise.race([
            Promise.resolve().then(() => fn(chatArr, contextSize, abort, type)),
            new Promise((resolve) => setTimeout(resolve, 5000)),
        ]).catch(() => {});
        if (aborted) break;
    }
    return { aborted };
}

export function getContext() {
    return {
        chat,
        characters,
        characterId: this_chid,
        groupId: selected_group,
        groups,
        chatId: getCurrentChatId(),
        name1,
        name2,
        eventSource,
        event_types,
        eventTypes: event_types,
        extensionPrompts: extension_prompts,
        extensionSettings: extension_settings,
        chatMetadata: chat_metadata,
        powerUserSettings: power_user,
        setExtensionPrompt,
        generateQuietPrompt,
        generateRaw,
        saveChat,
        saveSettingsDebounced,
        saveMetadataDebounced,
        reloadCurrentChat,
        clearChat,
        deleteLastMessage,
        addOneMessage,
        sendSystemMessage,
        registerSlashCommand,
        executeSlashCommands,
        executeSlashCommandsWithOptions,
        SlashCommandParser,
        SlashCommand,
        SlashCommandArgument,
        SlashCommandNamedArgument,
        ARGUMENT_TYPE,
        registerMacro,
        substituteParams,
        substituteParamsExtended,
        macros,
        Popup,
        callGenericPopup,
        callPopup,
        POPUP_TYPE,
        POPUP_RESULT,
        writeExtensionField,
        loadWorldInfo,
        saveWorldInfo,
        getSortedEntries,
        getWorldInfoPrompt,
        getTokenCount,
        getTokenCountAsync,
        getRequestHeaders,
        renderExtensionTemplateAsync,
        t,
        translate,
        uuidv4,
        ConnectionManagerRequestService,
    };
}

function projectChatDom() {
    if (typeof document === "undefined") return;
    ensureMountRoot();
    const chatEl = document.getElementById("chat");
    if (!chatEl || typeof chatEl.replaceChildren !== "function") return;
    if (chatEl.classList?.contains?.("scroll-host")) return;
    const html = (Array.isArray(chat) ? chat : [])
        .map((m, idx) => {
            const text = DOMPurify.sanitize(String(m?.mes || ""));
            const author = DOMPurify.sanitize(String(m?.name || (m?.is_user ? name1 : name2)));
            return `<div class="mes" mesid="${idx}" is_user="${Boolean(m?.is_user)}" ch_name="${author}"><div class="mes_block"><div class="mes_text">${text}</div></div></div>`;
        })
        .join("");
    chatEl.innerHTML = html;
}

export async function refreshFacadeContext() {
    const response = await fetch("/api/extensions/st-facade/context").catch(() => null);
    const data = response && response.ok ? await response.json().catch(() => ({})) : {};
    if (!data.extension_settings || typeof data.extension_settings !== "object") {
        const settingsRes = await fetch("/api/extensions/st-facade/settings").catch(() => null);
        if (settingsRes && settingsRes.ok) {
            const body = await settingsRes.json().catch(() => ({}));
            if (body.settings && typeof body.settings === "object") {
                data.extension_settings = body.settings;
            }
        }
    }
    if (Array.isArray(data.chat)) {
        chat.splice(
            0,
            chat.length,
            ...data.chat.map((row, idx) => ({
                mes: String(row?.mes || ""),
                is_user: Boolean(row?.is_user),
                is_system: Boolean(row?.is_system),
                name: String(row?.name || (row?.is_user ? (data.name1 || "You") : (data.name2 || "Narrator"))),
                send_date: row?.send_date || new Date().toISOString(),
                extra: row?.extra && typeof row.extra === "object" ? row.extra : (chat[idx]?.extra || {}),
                swipes: Array.isArray(row?.swipes) ? row.swipes : [String(row?.mes || "")],
                swipe_id: Number(row?.swipe_id || 0),
            }))
        );
    }
    if (Array.isArray(data.characters)) {
        characters.splice(0, characters.length, ...data.characters);
    }
    if (data.chat_metadata && typeof data.chat_metadata === "object") {
        Object.assign(chat_metadata, data.chat_metadata);
    }
    if (data.extension_settings && typeof data.extension_settings === "object") {
        for (const [k, v] of Object.entries(data.extension_settings)) {
            let incoming = v;
            // Character Creator compares "F_1.4" > "F_1.10" as strings, so a
            // finished settings file re-enters its wildcard migration forever
            // and never mounts the form. A later sentinel still skips that loop.
            if (
                k === "charCreator"
                && incoming
                && typeof incoming === "object"
                && !Array.isArray(incoming)
                && incoming.formatVersion === "F_1.10"
            ) {
                incoming = { ...incoming, formatVersion: "F_9" };
            }
            if (incoming && typeof incoming === "object" && !Array.isArray(incoming)) {
                extension_settings[k] = Object.assign({}, extension_settings[k] || {}, incoming);
            } else {
                extension_settings[k] = incoming;
            }
        }
    }
    name1 = data.name1 || "You";
    name2 = data.name2 || "";
    projectChatDom();
}

const SIMPLE_SELECTOR = /^(?:([a-z][\w-]*)#([A-Za-z_][\w:-]*)|#([A-Za-z_][\w:-]*)|([a-z][\w-]*))$/i;

function makeSimpleNode(sel) {
    const match = SIMPLE_SELECTOR.exec(String(sel || "").trim());
    if (!match || typeof document === "undefined") return null;
    const tag = match[1] || match[4] || "div";
    const id = match[2] || match[3] || "";
    const node = document.createElement(tag);
    if (id) node.id = id;
    return node;
}

function enableVivify(node) {
    if (!node || node.dataset?.etStVivify === "1" || typeof node.querySelector !== "function") return node;
    node.dataset.etStVivify = "1";
    const orig = node.querySelector.bind(node);
    node.querySelector = (sel) => {
        const found = orig(sel);
        if (found) return found;
        const made = makeSimpleNode(sel);
        if (!made) return null;
        node.appendChild(made);
        return enableVivify(made);
    };
    return node;
}

let stDomPromise = null;

export function ensureStDom() {
    if (typeof document === "undefined") return Promise.resolve();
    if (stDomPromise) return stDomPromise;
    stDomPromise = (async () => {
        let ids = [];
        try {
            const response = await fetch("/et-st/surface.json");
            const data = await response.json();
            ids = Array.isArray(data?.dom_ids) ? data.dom_ids : [];
        } catch {
            ids = [];
        }
        const idSet = new Set(ids.map((id) => String(id)).filter((id) => /^[A-Za-z_][\w:-]*$/.test(id)));
        const mount = () => document.getElementById("et-st-extension-mount") || document.body;
        if (!document.querySelector(".mes_stop")) {
            const stop = document.createElement("div");
            stop.className = "mes_stop";
            stop.hidden = true;
            mount()?.appendChild(stop);
        }
        const ensureId = (id) => {
            const existing = origGet.call(document, id);
            if (existing) return existing;
            const node = document.createElement("div");
            node.id = id;
            node.hidden = true;
            node.dataset.etStStub = "1";
            mount()?.appendChild(node);
            return enableVivify(node);
        };
        const origGet = Document.prototype.getElementById;
        const origQuery = Document.prototype.querySelector;
        const origQueryAll = Document.prototype.querySelectorAll;
        if (!Document.prototype.__etStDom) {
            Document.prototype.getElementById = function getElementById(id) {
                const found = origGet.call(this, id);
                if (found || !idSet.has(String(id))) return found;
                return ensureId(String(id));
            };
            Document.prototype.querySelector = function querySelector(sel) {
                const found = origQuery.call(this, sel);
                if (found) return found;
                const match = String(sel || "").match(/^#([A-Za-z_][\w:-]*)([\s\S]*)$/);
                if (!match || !idSet.has(match[1])) return null;
                const root = ensureId(match[1]);
                const rest = match[2].trim().replace(/^>\s*/, "");
                if (!rest) return root;
                return root.querySelector(rest);
            };
            Document.prototype.querySelectorAll = function querySelectorAll(sel) {
                const found = origQueryAll.call(this, sel);
                if (found?.length) return found;
                const one = this.querySelector(sel);
                if (!one) return found;
                return [one];
            };
            Document.prototype.__etStDom = true;
        }
    })();
    return stDomPromise;
}

function rootRelativeStUrl(url) {
    const text = String(url || "");
    if (text.startsWith("scripts/") || text.startsWith("lib/") || text.startsWith("css/")) return `/${text}`;
    return text;
}

if (typeof window !== "undefined") {
    if (!window.__etStFetchPatched && typeof window.fetch === "function") {
        const origFetch = window.fetch.bind(window);
        window.fetch = (input, init) => {
            if (typeof input === "string") return origFetch(rootRelativeStUrl(input), init);
            return origFetch(input, init);
        };
        window.__etStFetchPatched = true;
    }
    const installJqueryPlugins = (jq) => {
        if (!jq?.fn) return;
        if (typeof jq.fn.sortable !== "function") {
            jq.fn.sortable = function sortable() { return this; };
        }
        if (typeof jq.fn.select2 !== "function") {
            jq.fn.select2 = function select2() { return this; };
        }
    };
    installJqueryPlugins(window.jQuery);
    installJqueryPlugins($);
    const jq = window.jQuery;
    if (jq && !jq.__etStAjaxPatched && typeof jq.ajax === "function") {
        const origAjax = jq.ajax;
        jq.ajax = function ajax(url, options) {
            if (typeof url === "string") return origAjax.call(this, rootRelativeStUrl(url), options);
            if (url && typeof url === "object" && typeof url.url === "string") {
                return origAjax.call(this, Object.assign({}, url, { url: rootRelativeStUrl(url.url) }), options);
            }
            return origAjax.call(this, url, options);
        };
        jq.__etStAjaxPatched = true;
    }
    window.$ = $;
    window.jQuery = $;
    window.toastr = toastr;
    window.eventSource = eventSource;
    window.event_types = event_types;
    window.extension_settings = extension_settings;
    window.DOMPurify = DOMPurify;
    window.Handlebars = Handlebars;
    window.moment = moment;
    window.showdown = showdown;
    window._ = lodash;
    window.Fuse = Fuse;
    window.localforage = localforage;
    window.Popper = Popper;
    window.__etStTelemetry = __etTelemetry;
    window.SillyTavern = {
        getContext,
        libs: {
            jQuery: $,
            toastr,
            DOMPurify,
            Handlebars,
            moment,
            showdown,
            lodash,
            Fuse,
            localforage,
            Popper,
        },
        runGenerationInterceptors,
        registerExtensionInterceptor,
        executeSlashCommandsWithOptions,
        slash_commands,
    };
    window.addEventListener?.("et-st-narration-done", () => {
        refreshFacadeContext()
            .then(async () => {
                const lastIdx = Math.max(0, chat.length - 1);
                await eventSource.emit(event_types.MESSAGE_RECEIVED, lastIdx);
                await eventSource.emit(event_types.CHARACTER_MESSAGE_RENDERED, lastIdx);
                await eventSource.emit(event_types.GENERATION_ENDED, lastIdx);
            })
            .catch(() => {});
    });
    window.addEventListener?.("et-st-chat-changed", () => {
        refreshFacadeContext()
            .then(() => eventSource.emit(event_types.CHAT_CHANGED, getCurrentChatId()))
            .catch(() => {});
    });
    window.addEventListener?.("et-st-message-sent", () => {
        refreshFacadeContext()
            .then(async () => {
                const lastIdx = Math.max(0, chat.length - 1);
                await eventSource.emit(event_types.MESSAGE_SENT, lastIdx);
                await eventSource.emit(event_types.USER_MESSAGE_RENDERED, lastIdx);
                await eventSource.emit(event_types.GENERATION_STARTED, "normal", {}, false);
            })
            .catch(() => {});
    });
    window.addEventListener?.("et-st-message-swiped", () => {
        refreshFacadeContext()
            .then(() => eventSource.emit(event_types.MESSAGE_SWIPED, Math.max(0, chat.length - 1)))
            .catch(() => {});
    });
    window.addEventListener?.("et-st-message-edited", () => {
        refreshFacadeContext()
            .then(() => eventSource.emit(event_types.MESSAGE_EDITED, Math.max(0, chat.length - 1)))
            .catch(() => {});
    });
    window.addEventListener?.("et-st-message-deleted", () => {
        refreshFacadeContext()
            .then(() => eventSource.emit(event_types.MESSAGE_DELETED, chat.length))
            .catch(() => {});
    });
}
