import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react';
import { createPortal } from 'react-dom';

function parseTags(raw) {
    if (Array.isArray(raw)) {
        return raw.map((t) => String(t || '').trim()).filter(Boolean);
    }
    return String(raw || '')
        .split(',')
        .map((t) => t.trim())
        .filter(Boolean);
}

function uniqPreserve(list) {
    const seen = new Set();
    const out = [];
    for (const item of list) {
        const key = item.toLowerCase();
        if (seen.has(key)) continue;
        seen.add(key);
        out.push(item);
    }
    return out;
}

function menuPosition(triggerEl) {
    if (!triggerEl) return null;
    const r = triggerEl.getBoundingClientRect();
    const gap = 4;
    const vw = window.innerWidth;
    const vh = window.innerHeight;
    const width = Math.min(Math.max(r.width, 12 * 16), Math.min(28 * 16, vw - 16));
    const spaceBelow = vh - r.bottom - gap;
    const spaceAbove = r.top - gap;
    const preferUp = spaceBelow < 160 && spaceAbove > spaceBelow;
    const maxHeight = Math.max(120, Math.min(240, preferUp ? spaceAbove : spaceBelow));
    const left = Math.min(Math.max(8, r.left), Math.max(8, vw - width - 8));
    return {
        position: 'fixed',
        left,
        width,
        maxHeight,
        top: preferUp ? 'auto' : r.bottom + gap,
        bottom: preferUp ? vh - r.top + gap : 'auto',
        preferUp,
    };
}

/**
 * Chip tags input with et-combobox suggestion autofill.
 */
export default function StudioTagsField({
    value = '',
    onChange,
    suggestions = [],
    placeholder = 'Add tag…',
    disabled = false,
}) {
    const tags = useMemo(() => parseTags(value), [value]);
    const [draft, setDraft] = useState('');
    const [open, setOpen] = useState(false);
    const [pos, setPos] = useState(null);
    const boxRef = useRef(null);
    const inputRef = useRef(null);
    const listRef = useRef(null);

    const suggestionPool = useMemo(() => {
        const owned = new Set(tags.map((t) => t.toLowerCase()));
        return uniqPreserve(
            (suggestions || [])
                .map((t) => String(t || '').trim())
                .filter((t) => t && !owned.has(t.toLowerCase())),
        );
    }, [suggestions, tags]);

    const filtered = useMemo(() => {
        const q = draft.trim().toLowerCase();
        if (!q) return suggestionPool.slice(0, 12);
        return suggestionPool.filter((t) => t.toLowerCase().includes(q)).slice(0, 12);
    }, [draft, suggestionPool]);

    const commit = (raw) => {
        const next = uniqPreserve([...tags, ...parseTags(raw)]);
        onChange?.(next.join(', '));
        setDraft('');
    };

    const removeAt = (idx) => {
        const next = tags.filter((_, i) => i !== idx);
        onChange?.(next.join(', '));
    };

    const reposition = useCallback(() => {
        const next = menuPosition(boxRef.current);
        if (next) setPos(next);
    }, []);

    useLayoutEffect(() => {
        if (!open) {
            setPos(null);
            return undefined;
        }
        reposition();
        const onReposition = () => reposition();
        window.addEventListener('resize', onReposition);
        window.addEventListener('scroll', onReposition, true);
        return () => {
            window.removeEventListener('resize', onReposition);
            window.removeEventListener('scroll', onReposition, true);
        };
    }, [open, reposition, filtered.length]);

    useEffect(() => {
        if (!open) return undefined;
        const onDoc = (e) => {
            const t = e.target;
            if (boxRef.current?.contains(t)) return;
            if (listRef.current?.contains(t)) return;
            setOpen(false);
        };
        const id = window.setTimeout(() => {
            document.addEventListener('mousedown', onDoc);
        }, 0);
        return () => {
            window.clearTimeout(id);
            document.removeEventListener('mousedown', onDoc);
        };
    }, [open]);

    const showList = open && filtered.length > 0 && !disabled;
    const preferUp = Boolean(pos?.preferUp);

    const menu = showList
        ? createPortal(
            <ul
                ref={listRef}
                className={`et-combobox__list et-combobox__list--portal ${preferUp ? 'et-combobox__list--up' : ''}`.trim()}
                style={pos || { position: 'fixed', left: -9999, top: 0, visibility: 'hidden' }}
                role="listbox"
            >
                {filtered.map((item) => (
                    <li key={item}>
                        <button
                            type="button"
                            className="et-combobox__item"
                            onMouseDown={(e) => e.preventDefault()}
                            onClick={(e) => {
                                e.preventDefault();
                                e.stopPropagation();
                                commit(item);
                                setOpen(true);
                                inputRef.current?.focus();
                            }}
                        >
                            {item}
                        </button>
                    </li>
                ))}
            </ul>,
            document.body,
        )
        : null;

    return (
        <div className={`et-studio-tags${disabled ? ' is-disabled' : ''}`}>
            <div
                ref={boxRef}
                className="et-studio-tags__box"
                onClick={() => {
                    if (!disabled) inputRef.current?.focus();
                }}
            >
                {tags.map((tag, idx) => (
                    <span key={`${tag}-${idx}`} className="et-studio-tags__chip">
                        {tag}
                        {!disabled ? (
                            <button
                                type="button"
                                className="et-studio-tags__chip-x"
                                aria-label={`Remove ${tag}`}
                                onMouseDown={(e) => e.preventDefault()}
                                onClick={(e) => {
                                    e.stopPropagation();
                                    removeAt(idx);
                                }}
                            >
                                ×
                            </button>
                        ) : null}
                    </span>
                ))}
                <input
                    ref={inputRef}
                    className="et-studio-tags__input"
                    value={draft}
                    disabled={disabled}
                    placeholder={tags.length ? '' : placeholder}
                    aria-autocomplete="list"
                    aria-expanded={showList}
                    onChange={(e) => {
                        setDraft(e.target.value);
                        setOpen(true);
                    }}
                    onFocus={() => setOpen(true)}
                    onKeyDown={(e) => {
                        if (e.key === 'Enter' || e.key === ',') {
                            e.preventDefault();
                            if (draft.trim()) {
                                commit(draft);
                                setOpen(true);
                            }
                        } else if (e.key === 'Backspace' && !draft && tags.length) {
                            removeAt(tags.length - 1);
                        } else if (e.key === 'Escape') {
                            setOpen(false);
                        }
                    }}
                    onBlur={() => {
                        if (draft.trim()) commit(draft);
                    }}
                />
            </div>
            {menu}
        </div>
    );
}

export { parseTags, uniqPreserve };
