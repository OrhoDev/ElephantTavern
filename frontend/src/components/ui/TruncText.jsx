import { useLayoutEffect, useRef, useState } from 'react';

/** Renders text; sets `title` only when the visible content is actually truncated. */
export default function TruncText({ as: Tag = 'span', className, children, titleText, ...rest }) {
    const text = String(children ?? '');
    const tipSource = titleText != null ? String(titleText) : text;
    const ref = useRef(null);
    const [tip, setTip] = useState('');

    useLayoutEffect(() => {
        const el = ref.current;
        if (!el) return undefined;
        const sync = () => {
            const clipped =
                el.scrollWidth > el.clientWidth + 1
                || el.scrollHeight > el.clientHeight + 1;
            setTip(clipped ? tipSource : '');
        };
        sync();
        if (typeof ResizeObserver === 'undefined') return undefined;
        const ro = new ResizeObserver(sync);
        ro.observe(el);
        return () => ro.disconnect();
    }, [text, tipSource]);

    return (
        <Tag ref={ref} className={className} title={tip || undefined} {...rest}>
            {text}
        </Tag>
    );
}
