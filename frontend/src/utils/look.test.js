// @vitest-environment happy-dom
import { afterEach, beforeEach, describe, expect, it } from 'vitest';
import { applyLook, DEFAULT_LOOK, inkOn, loadLook, normalizeLook, persistLook } from './look';
import { lookToJson, parseLook, withoutOutsideLinks } from './lookFile';

const root = document.documentElement;

describe('look', () => {
    beforeEach(() => localStorage.clear());
    afterEach(() => {
        applyLook(DEFAULT_LOOK);
        window.history.replaceState({}, '', '/');
    });

    it('keeps only what it knows', () => {
        expect(normalizeLook({ theme: 'pink', width: 'wide', accent: 'red', css: 4 })).toEqual({ ...DEFAULT_LOOK, width: 'wide' });
        persistLook({ theme: 'light', accent: '#3366FF' });
        expect(loadLook()).toMatchObject({ theme: 'light', accent: '#3366ff' });
    });

    it('sets the theme, the width and a readable button text', () => {
        applyLook({ theme: 'light', width: 'narrow', accent: '#223366' });
        expect(root.getAttribute('data-theme')).toBe('light');
        expect(root.style.getPropertyValue('--story-max')).toBe('46rem');
        expect(root.style.getPropertyValue('--accent-text')).toBe('#ffffff');
        expect(inkOn('#ffe08a')).toBe('#141416');
        applyLook(DEFAULT_LOOK);
        expect(root.style.getPropertyValue('--accent')).toBe('');
    });

    it('applies own CSS, and ?plain leaves it out', () => {
        applyLook({ css: 'body { color: red; }' });
        expect(document.getElementById('et-own-css').textContent).toContain('red');
        window.history.replaceState({}, '', '/?plain');
        applyLook({ css: 'body { color: red; }' });
        expect(document.getElementById('et-own-css')).toBeNull();
    });
});

describe('look file', () => {
    it('goes out and comes back', () => {
        const look = { ...DEFAULT_LOOK, theme: 'light', css: '.a { color: red; }' };
        expect(parseLook(lookToJson({ look, fontMode: 'themed', proseSize: 'compact' }))).toMatchObject({ look, fontMode: 'themed', proseSize: 'compact' });
        expect(() => parseLook('{"kind":"other"}')).toThrow('not a look');
        expect(() => parseLook('nope')).toThrow('not a look');
    });

    it.each([
        '@import "https://a.example/x.css";',
        '.a { background: url(https://a.example/x.png); }',
        '.a { background: url( "//a.example/x.png" ); }',
        '.a { background: \\75rl(https://a.example/x.png); }',
        '.a { background: image-set("https://a.example/x.png" 1x); }',
    ])('does not let somebody else\'s look call out: %s', (css) => {
        expect(withoutOutsideLinks(css)).not.toMatch(/(url|import|image-set)[^;]*example/i);
    });

    it('keeps pictures that are inside the file', () => {
        const css = '.a { background: url("data:image/png;base64,AAAA"); }';
        expect(withoutOutsideLinks(css)).toBe(css);
    });
});
