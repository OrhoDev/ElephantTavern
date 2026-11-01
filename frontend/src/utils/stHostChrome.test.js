/** @vitest-environment happy-dom */

import { afterEach, describe, expect, it } from 'vitest';
import {
    $,
    POPUP_RESULT,
    POPUP_TYPE,
    Popup,
    callGenericPopup,
    renderExtensionTemplateAsync,
} from '../../public/et-st/impl.js';

afterEach(() => {
    document.querySelectorAll('.et-st-popup-overlay').forEach((node) => node.remove());
});

describe('ST host Popup', () => {
    it('shows TEXT and resolves cancel from the overlay', async () => {
        const shown = callGenericPopup('<p>Hello host</p>', POPUP_TYPE.TEXT);
        const overlay = document.querySelector('.et-st-popup-overlay');
        expect(overlay).toBeTruthy();
        expect(overlay.textContent).toContain('Hello host');
        overlay.dispatchEvent(new MouseEvent('click', { bubbles: true }));
        await expect(shown).resolves.toBe(POPUP_RESULT.CANCELLED);
        expect(document.querySelector('.et-st-popup-overlay')).toBeNull();
    });

    it('Popup.show.confirm returns false on cancel and true on OK', async () => {
        const pending = Popup.show.confirm('Restore default', 'Are you sure?');
        document.querySelector('.et-st-popup__cancel').click();
        await expect(pending).resolves.toBe(false);

        const okPending = Popup.show.confirm('Keep it');
        document.querySelector('.et-st-popup__ok').click();
        await expect(okPending).resolves.toBe(true);
    });

    it('Popup.show.input returns the typed value', async () => {
        const pending = Popup.show.input('Name', 'Ada');
        const input = document.querySelector('.et-st-popup__input');
        expect(input.value).toBe('Ada');
        input.value = 'Grace';
        document.querySelector('.et-st-popup__ok').click();
        await expect(pending).resolves.toBe('Grace');
    });
});

describe('ST host $', () => {
    it('delegates .on and applies .css / .after', () => {
        document.body.innerHTML = '<div id="host"><button type="button" class="hit">x</button></div>';
        const clicks = [];
        $('#host').on('click', '.hit', () => clicks.push(1));
        document.querySelector('.hit').click();
        expect(clicks).toEqual([1]);
        $('#host').css('color', 'red');
        expect(document.getElementById('host').style.color).toBe('red');
        $('<span class="after-me">n</span>').insertAfter('#host');
        expect(document.querySelector('.after-me')).toBeTruthy();
    });
});

describe('ST host templates', () => {
    it('compiles a fetched Handlebars template into the dock', async () => {
        const dock = document.createElement('div');
        dock.id = 'extensions_settings';
        document.body.appendChild(dock);
        const originalFetch = globalThis.fetch;
        globalThis.fetch = async (url) => {
            if (String(url).includes('settings.html')) {
                return {
                    ok: true,
                    text: async () => '<div class="inline-drawer">{{title}}</div>',
                };
            }
            return { ok: false, text: async () => '' };
        };
        try {
            const html = await renderExtensionTemplateAsync('third-party/demo-ext', 'settings', { title: 'Colorizer' });
            expect(html).toContain('Colorizer');
            dock.insertAdjacentHTML('beforeend', html);
            expect(dock.querySelector('.inline-drawer')?.textContent).toBe('Colorizer');
        } finally {
            globalThis.fetch = originalFetch;
        }
    });
});
