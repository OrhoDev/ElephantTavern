import { useEffect, useLayoutEffect, useRef } from 'react';

const ITEMS = [
    { creationType: 'character', label: 'Character' },
    { creationType: 'world', label: 'World' },
    { creationType: 'technique', label: 'Technique' },
    { creationType: 'other', label: 'Other' },
];

export default function ForgeMenu({ open, anchorRef, onClose, onPick }) {
    const bubbleRef = useRef(null);

    useLayoutEffect(() => {
        if (!open || !anchorRef?.current || !bubbleRef.current) return;
        const anchor = anchorRef.current;
        const bubble = bubbleRef.current;
        const r = anchor.getBoundingClientRect();
        const margin = 8;
        bubble.style.position = 'fixed';
        bubble.style.top = `${r.bottom + margin}px`;
        bubble.style.left = `${r.left + r.width / 2}px`;
        bubble.style.transform = 'translateX(-50%)';
        bubble.style.zIndex = '6500';

        const pad = 12;
        const rect = bubble.getBoundingClientRect();
        if (rect.right > window.innerWidth - pad) {
            bubble.style.left = `${window.innerWidth - pad - rect.width / 2}px`;
        }
        if (rect.left < pad) {
            bubble.style.left = `${pad + rect.width / 2}px`;
        }
    }, [open, anchorRef]);

    useEffect(() => {
        if (!open) return;
        const onDoc = (e) => {
            const t = e.target;
            if (bubbleRef.current?.contains(t)) return;
            if (anchorRef?.current?.contains(t)) return;
            onClose();
        };
        const onKey = (e) => {
            if (e.key === 'Escape') onClose();
        };
        document.addEventListener('mousedown', onDoc);
        document.addEventListener('keydown', onKey);
        return () => {
            document.removeEventListener('mousedown', onDoc);
            document.removeEventListener('keydown', onKey);
        };
    }, [open, onClose, anchorRef]);

    if (!open) return null;

    return (
        <div ref={bubbleRef} className="et-forge-menu" role="menu" aria-label="Forge quick menu">
            <ul className="et-forge-menu__list">
                {ITEMS.map(({ creationType, label }) => (
                    <li key={creationType} className="et-forge-menu__item">
                        <button
                            type="button"
                            role="menuitem"
                            className="et-forge-menu__btn"
                            onClick={() => onPick(creationType)}
                        >
                            {label}
                        </button>
                    </li>
                ))}
            </ul>
        </div>
    );
}
