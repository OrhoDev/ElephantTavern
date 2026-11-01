import fs from "node:fs";
import path from "node:path";
import { pathToFileURL } from "node:url";
import { registerHooks } from "node:module";

const stdin = fs.readFileSync(0, "utf8");
const input = JSON.parse(stdin || "{}");
const publicRoot = path.resolve(input.publicRoot || path.join(process.cwd(), "public"));
const extDirs = Array.isArray(input.extensions) ? input.extensions : [];

const telemetryMisses = {};
let activeEffects = new Set();
const activity = { domWrites: 0 };

function noteDom(payload) {
    if (payload == null || payload === false) return;
    if (typeof payload === "string") {
        if (payload.trim()) activity.domWrites += 1;
        return;
    }
    if (typeof payload === "object") activity.domWrites += 1;
}

function recordEffect(kind) {
    activeEffects.add(kind);
}

function setupBrowserGlobals() {
    globalThis.__etStTelemetry = {
        counts: telemetryMisses,
        miss(name) {
            telemetryMisses[name] = (telemetryMisses[name] || 0) + 1;
        },
        effect(kind) {
            recordEffect(kind);
        },
    };

    const elStore = new Map();
    const makeEl = (id = "") => ({
        id,
        nodeType: 1,
        tagName: "DIV",
        nodeName: "DIV",
        ownerDocument: null,
        value: "",
        checked: false,
        hidden: false,
        innerHTML: "",
        textContent: "",
        style: {},
        dataset: new Proxy({ summarySource: "main,webllm", i18n: "" }, {
            get(t, p) {
                if (typeof p === "symbol") return t[p];
                return t[p] ?? "";
            },
        }),
        classList: {
            add() {},
            remove() {},
            toggle() {},
            contains() { return false; },
        },
        appendChild(c) { noteDom(c); return c; },
        removeChild(c) { return c; },
        insertBefore(c) { noteDom(c); return c; },
        replaceChild(c) { noteDom(c); return c; },
        replaceWith() {},
        append(...args) { args.forEach(noteDom); },
        prepend(...args) { args.forEach(noteDom); },
        remove() {},
        replaceChildren(...args) { args.forEach(noteDom); },
        insertAdjacentHTML(_pos, html) { noteDom(html); },
        insertAdjacentElement(_pos, el) { noteDom(el); return el; },
        contains() { return false; },
        matches() { return false; },
        getBoundingClientRect() { return { top: 0, left: 0, right: 0, bottom: 0, width: 0, height: 0 }; },
        addEventListener() {},
        removeEventListener() {},
        dispatchEvent() { return true; },
        setAttribute() {},
        getAttribute() { return ""; },
        removeAttribute() {},
        getContext() { return { clearRect() {}, fillRect() {}, drawImage() {}, getImageData: () => ({ data: [] }), putImageData() {}, beginPath() {}, arc() {}, fill() {}, stroke() {} }; },
        querySelector(sel) { return makeEl(sel); },
        querySelectorAll() { return [makeEl()]; },
        closest() { return makeEl(); },
        cloneNode() { return makeEl(id); },
        get firstElementChild() { return null; },
        get firstChild() { return null; },
        get children() { return []; },
        get childNodes() { return []; },
        get content() { return { firstElementChild: makeEl(id), cloneNode: () => makeEl(id), querySelector: () => makeEl(id), querySelectorAll: () => [makeEl(id)] }; },
        click() {},
    });

    const doc = {
        body: makeEl("body"),
        head: makeEl("head"),
        documentElement: makeEl("html"),
        getElementById(id) {
            if (!elStore.has(id)) elStore.set(id, makeEl(id));
            return elStore.get(id);
        },
        querySelector(sel) { return makeEl(sel); },
        querySelectorAll() { return [makeEl()]; },
        createElement(tag) { return makeEl(tag); },
        createTextNode(text) { return makeEl(text); },
        createRange() {
            return {
                selectNodeContents() {},
                collapse() {},
                setStart() {},
                setEnd() {},
                createContextualFragment: (html) => makeEl(html),
                getBoundingClientRect: () => ({ top: 0, left: 0, width: 0, height: 0 }),
            };
        },
        addEventListener() {},
        removeEventListener() {},
    };

    console.log = () => {};
    console.info = () => {};
    console.debug = () => {};
    console.warn = () => {};
    console.error = () => {};
    globalThis.document = doc;
    globalThis.window = globalThis;
    globalThis.self = globalThis;
    globalThis.addEventListener = () => {};
    globalThis.removeEventListener = () => {};
    globalThis.dispatchEvent = () => true;
    globalThis.HTMLElement = class HTMLElement {};
    globalThis.HTMLSelectElement = class HTMLSelectElement extends globalThis.HTMLElement {};
    globalThis.HTMLInputElement = class HTMLInputElement extends globalThis.HTMLElement {};
    globalThis.HTMLTextAreaElement = class HTMLTextAreaElement extends globalThis.HTMLElement {};
    globalThis.HTMLCanvasElement = class HTMLCanvasElement extends globalThis.HTMLElement {};
    globalThis.CSS = { escape: (s) => String(s ?? ""), supports: () => true };
    globalThis.Option = class Option {
        constructor(text = "", value = "", defaultSelected = false, selected = false) {
            this.text = text;
            this.value = value;
            this.defaultSelected = defaultSelected;
            this.selected = selected;
        }
    };
    globalThis.Audio = class Audio {
        constructor(src = "") { this.src = src; }
        play() { return Promise.resolve(); }
        pause() {}
        load() {}
        addEventListener() {}
        removeEventListener() {}
    };
    globalThis.AudioContext = class AudioContext {
        createGain() { return { connect() {}, gain: { value: 1 } }; }
        createOscillator() { return { connect() {}, start() {}, stop() {}, frequency: { value: 440 } }; }
        createBufferSource() { return { connect() {}, start() {}, stop() {} }; }
        decodeAudioData() { return Promise.resolve({}); }
        resume() { return Promise.resolve(); }
        close() { return Promise.resolve(); }
    };
    globalThis.webkitAudioContext = globalThis.AudioContext;
    globalThis.event_types = new Proxy({}, { get: (_t, p) => String(p) });
    globalThis.eventSource = null;
    globalThis.requestAnimationFrame = (cb) => setTimeout(cb, 0);
    globalThis.cancelAnimationFrame = () => {};
    globalThis.Notification = class Notification { static permission = "denied"; static requestPermission = async () => "denied"; };
    globalThis.OffscreenCanvas = class OffscreenCanvas { getContext() { return {}; } };
    globalThis.PIXI = new Proxy({}, { get: () => function () { return {}; } });
    globalThis.location = { href: "http://localhost:5173/", origin: "http://localhost:5173" };
    globalThis.localStorage = {
        _s: {},
        getItem(k) { return this._s[k] ?? null; },
        setItem(k, v) { this._s[k] = String(v); },
        removeItem(k) { delete this._s[k]; },
    };
    globalThis.sessionStorage = globalThis.localStorage;
    globalThis.Event = class Event {
        constructor(type, opts = {}) { this.type = type; this.bubbles = !!opts.bubbles; }
    };
    globalThis.CustomEvent = class CustomEvent extends globalThis.Event {
        constructor(type, opts = {}) { super(type, opts); this.detail = opts.detail; }
    };
    globalThis.MutationObserver = class MutationObserver {
        observe() {}
        disconnect() {}
    };
    globalThis.ResizeObserver = class ResizeObserver {
        observe() {}
        disconnect() {}
    };
    globalThis.fetch = async (url, opts = {}) => {
        const u = String(url || "");
        if (u.includes("/api/extensions/st-facade/prompt")) {
            recordEffect("setExtensionPrompt");
            return { ok: true, status: 200, json: async () => ({ stored: true }), text: async () => "{}" };
        }
        if (u.includes("/api/extensions/st-facade/quiet")) {
            recordEffect("quietPrompt");
            return { ok: true, status: 200, json: async () => ({ text: "Stub summary output." }), text: async () => "Stub summary output." };
        }
        if (u.includes("/api/extensions/st-facade/context")) {
            return {
                ok: true,
                status: 200,
                json: async () => ({
                    chat: [
                        { mes: "Hello Kim.", is_user: true, name: "You", extra: {} },
                        { mes: "Hey yourself.", is_user: false, name: "Kim Pine", extra: {} },
                    ],
                    characters: [{ name: "Kim Pine", avatar: "kim.png" }],
                    name1: "You",
                    name2: "Kim Pine",
                }),
                text: async () => "{}",
            };
        }
        if (u.endsWith(".html") || u.endsWith(".json")) {
            return { ok: true, status: 200, json: async () => ({}), text: async () => "<div id='ext_tpl'></div>" };
        }
        return { ok: true, status: 200, json: async () => ({}), text: async () => "{}" };
    };
}

setupBrowserGlobals();
process.on("uncaughtException", () => {});
process.on("unhandledRejection", () => {});
globalThis.setInterval = () => 0;
globalThis.clearInterval = () => {};
const _origSetTimeout = globalThis.setTimeout;
globalThis.setTimeout = (fn, ms, ...args) => {
    const t = _origSetTimeout(fn, Math.min(Number(ms) || 0, 20), ...args);
    return t;
};

let currentExtRoot = "";

registerHooks({
    resolve(specifier, context, nextResolve) {
        const clean = specifier.split("?")[0];
        if (clean.startsWith("/")) {
            const cand = path.join(publicRoot, clean.slice(1));
            if (fs.existsSync(cand) && fs.statSync(cand).isFile()) {
                return { url: pathToFileURL(cand).href, shortCircuit: true };
            }
        }
        if (clean.startsWith(".") && context.parentURL) {
            const parentPath = new URL(context.parentURL).pathname.replace(/^\/([A-Za-z]:)/, "$1");
            const resolvedLocal = path.resolve(path.dirname(parentPath), clean);
            const extRootNorm = currentExtRoot ? path.resolve(currentExtRoot) : "";
            const isInsideCurrentExt = extRootNorm && resolvedLocal.toLowerCase().startsWith(extRootNorm.toLowerCase());
            if (isInsideCurrentExt) {
                const localCandidates = [resolvedLocal, `${resolvedLocal}.js`, `${resolvedLocal}.mjs`, path.join(resolvedLocal, "index.js")];
                for (const c of localCandidates) {
                    if (fs.existsSync(c) && fs.statSync(c).isFile()) {
                        return { url: pathToFileURL(c).href, shortCircuit: true };
                    }
                }
            }
            const parentInExtensions = parentPath.replace(/\\/g, "/").includes("/scripts/extensions/");
            if (parentInExtensions) {
                const localCandidates = [resolvedLocal, `${resolvedLocal}.js`, `${resolvedLocal}.mjs`, path.join(resolvedLocal, "index.js")];
                for (const c of localCandidates) {
                    if (fs.existsSync(c) && fs.statSync(c).isFile() && c.replace(/\\/g, "/").includes("/scripts/extensions/")) {
                        return { url: pathToFileURL(c).href, shortCircuit: true };
                    }
                }
            }
            const baseName = path.basename(clean);
            const stripped = clean.replace(/^(\.\.\/)+/, "").replace(/^\.\//, "");
            const publicGuesses = [
                path.join(publicRoot, stripped),
                path.join(publicRoot, "scripts", stripped),
                path.join(publicRoot, "scripts", "extensions", stripped),
                path.join(publicRoot, baseName),
                path.join(publicRoot, "scripts", baseName),
                path.join(publicRoot, "scripts", "extensions", baseName),
                path.join(publicRoot, "scripts", "slash-commands", baseName),
                path.join(publicRoot, "scripts", "macros", baseName),
                path.join(publicRoot, "scripts", "autocomplete", baseName),
                path.join(publicRoot, "scripts", "util", baseName),
            ];
            for (const g of publicGuesses) {
                const withJs = g.endsWith(".js") ? [g] : [g, `${g}.js`];
                for (const fileCand of withJs) {
                    if (fs.existsSync(fileCand) && fs.statSync(fileCand).isFile()) {
                        return { url: pathToFileURL(fileCand).href, shortCircuit: true };
                    }
                }
            }
            if (!isInsideCurrentExt) {
                const localCandidates = [resolvedLocal, `${resolvedLocal}.js`, `${resolvedLocal}.mjs`, path.join(resolvedLocal, "index.js")];
                for (const c of localCandidates) {
                    if (fs.existsSync(c) && fs.statSync(c).isFile()) {
                        return { url: pathToFileURL(c).href, shortCircuit: true };
                    }
                }
            }
        }
        return nextResolve(specifier, context);
    },
});

const results = {};

for (const extDir of extDirs) {
    currentExtRoot = extDir;
    activeEffects = new Set();
    for (const k of Object.keys(telemetryMisses)) delete telemetryMisses[k];

    let manifest = {};
    try {
        manifest = JSON.parse(fs.readFileSync(path.join(extDir, "manifest.json"), "utf8"));
    } catch {
        results[extDir] = { load: false, init: false, play_effect: false, error: "bad manifest" };
        continue;
    }
    const entryRel = String(manifest.js || "index.js").replace(/^\/+/, "");
    const entryFile = path.join(extDir, entryRel);
    if (!fs.existsSync(entryFile)) {
        results[extDir] = { load: false, init: false, play_effect: false, error: "missing entry js" };
        continue;
    }

    let loaded = false;
    let inited = false;
    let errText = "";
    const work = [];
    try {
        const scriptMod = await import(pathToFileURL(path.join(publicRoot, "script.js")).href);
        const implMod = await import(pathToFileURL(path.join(publicRoot, "et-st", "impl.js")).href);
        const prompts = implMod.extension_prompts && typeof implMod.extension_prompts === "object"
            ? implMod.extension_prompts
            : {};
        const promptBefore = JSON.stringify(prompts);
        activity.domWrites = 0;
        const cmdBefore = scriptMod.SlashCommandParser?._commands?.length || 0;
        const countListeners = (obj) => Object.values(obj || {}).reduce((acc, arr) => acc + (Array.isArray(arr) ? arr.length : 0), 0);
        const listenersBefore = countListeners(scriptMod.eventSource?._listeners);

        const mod = await import(pathToFileURL(entryFile).href);
        loaded = true;
        if (typeof mod.init === "function") {
            await Promise.race([
                Promise.resolve().then(() => mod.init()),
                new Promise((resolve) => setTimeout(resolve, 100)),
            ]);
        }
        inited = true;

        const freshCommands = (scriptMod.SlashCommandParser?._commands || []).slice(cmdBefore);
        let slashRan = 0;
        for (const cmd of freshCommands) {
            if (typeof cmd?.callback !== "function") continue;
            try {
                let finished = false;
                await Promise.race([
                    Promise.resolve().then(() => cmd.callback({}, "")).then(() => { finished = true; }),
                    new Promise((resolve) => setTimeout(resolve, 200)),
                ]);
                if (finished) slashRan += 1;
            } catch {
                /* a registered command that throws did not run */
            }
        }
        if (slashRan > 0) {
            recordEffect("slashRan");
            work.push(`slash:${slashRan}`);
        }
        const listenersAfter = countListeners(scriptMod.eventSource?._listeners);
        if (listenersAfter > listenersBefore) recordEffect("eventListener");

        const interceptorName = manifest.generate_interceptor;
        if (interceptorName && typeof globalThis[interceptorName] === "function") {
            const chatProbe = [
                { mes: "Hello Kim.", is_user: true, name: "You", extra: {} },
                { mes: "Hey yourself.", is_user: false, name: "Kim Pine", extra: {} },
            ];
            const beforeChat = JSON.stringify(chatProbe);
            const beforePrompt = JSON.stringify(prompts);
            try {
                let finished = false;
                await Promise.race([
                    Promise.resolve().then(() => globalThis[interceptorName](chatProbe, 2048, () => {}, "normal")).then(() => { finished = true; }),
                    new Promise((resolve) => setTimeout(resolve, 500)),
                ]);
                if (finished && (JSON.stringify(chatProbe) !== beforeChat || JSON.stringify(prompts) !== beforePrompt)) {
                    recordEffect("interceptorDidWork");
                    work.push("interceptor");
                }
            } catch {
                /* interceptor threw, so it did not run */
            }
        }

        if (scriptMod.eventSource && typeof scriptMod.eventSource.emit === "function") {
            if (typeof scriptMod.refreshFacadeContext === "function") {
                await scriptMod.refreshFacadeContext().catch(() => {});
            }
            await scriptMod.eventSource.emit("APP_READY").catch(() => {});
            await scriptMod.eventSource.emit("CHAT_CHANGED", "live").catch(() => {});
            await scriptMod.eventSource.emit("MESSAGE_SENT", 0).catch(() => {});
            await scriptMod.eventSource.emit("CHARACTER_MESSAGE_RENDERED", 1).catch(() => {});
            await scriptMod.eventSource.emit("MESSAGE_RECEIVED", 1).catch(() => {});
            await scriptMod.eventSource.emit("GENERATION_ENDED", 1).catch(() => {});
        }
        if (activity.domWrites > 0) {
            recordEffect("dom");
            work.push(`dom:${activity.domWrites}`);
        }
        if (JSON.stringify(prompts) !== promptBefore) {
            const wrote = Object.values(prompts).some((row) => String(row?.value || "").trim());
            if (wrote) {
                recordEffect("promptText");
                work.push("prompt");
            }
        }
        void listenersBefore;
    } catch (err) {
        errText = String(err?.message || err || "");
    }

    results[extDir] = {
        load: loaded,
        init: inited,
        play_effect: work.length > 0,
        worked: work.length > 0,
        work,
        effects: [...activeEffects],
        telemetry_misses: { ...telemetryMisses },
        error: errText.slice(0, 240),
    };
}

process.stdout.write(JSON.stringify(results));
process.exit(0);
