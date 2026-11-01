/**
 * Small EventEmitter matching SillyTavern's /lib/eventemitter.js named export.
 */
export class EventEmitter {
    constructor() {
        this._listeners = {};
    }

    on(type, handler) {
        if (typeof handler === "function") (this._listeners[type] ??= []).push(handler);
        return this;
    }

    addListener(type, handler) {
        return this.on(type, handler);
    }

    once(type, handler) {
        if (typeof handler !== "function") return this;
        const wrapped = (...args) => {
            this.off(type, wrapped);
            return handler(...args);
        };
        return this.on(type, wrapped);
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

    removeListener(type, handler) {
        return this.off(type, handler);
    }

    emit(type, ...args) {
        for (const handler of [...(this._listeners[type] || [])]) {
            try {
                handler(...args);
            } catch {
                /* extension listeners must not break the host */
            }
        }
        return this;
    }

    listenerCount(type) {
        return (this._listeners[type] || []).length;
    }
}

export default EventEmitter;
