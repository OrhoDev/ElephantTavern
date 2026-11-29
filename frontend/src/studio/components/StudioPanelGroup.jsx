import { useRef, useState } from 'react';
import { Icons } from '../../components/ui/Icons';
import StudioHint from './StudioHint';

export default function StudioPanelGroup({
    title,
    hint = null,
    flush = false,
    nested = false,
    row = false,
    rowLg = false,
    defaultOpen = true,
    open: controlledOpen,
    onOpenChange,
    mark = '',
    trail = null,
    actions = null,
    className = '',
    rootRef = null,
    children,
}) {
    const [internalOpen, setInternalOpen] = useState(defaultOpen);
    const isControlled = controlledOpen !== undefined;
    const open = isControlled ? controlledOpen : internalOpen;
    const headRowRef = useRef(null);

    const toggle = () => {
        const next = !open;
        if (onOpenChange) onOpenChange(next);
        else setInternalOpen(next);
        if (next && !nested) {
            requestAnimationFrame(() => {
                headRowRef.current?.scrollIntoView({ block: 'nearest', inline: 'nearest' });
            });
        }
    };

    const rootCls = [
        'et-studio-panel-group',
        flush ? 'et-studio-panel-group--flush' : '',
        nested ? 'et-studio-panel-group--nested' : '',
        row ? 'et-studio-panel-group--row' : '',
        row && rowLg ? 'et-studio-panel-group--row-lg' : '',
        open ? 'et-studio-panel-group--open' : 'et-studio-panel-group--collapsed',
        className,
    ].filter(Boolean).join(' ');

    const Tag = nested ? 'div' : 'section';

    return (
        <Tag ref={rootRef} className={rootCls}>
            <div ref={headRowRef} className="et-studio-panel-group__head-row">
                <div className="et-studio-panel-group__title">
                    <button
                        type="button"
                        className="et-studio-panel-group__head"
                        onClick={toggle}
                        aria-expanded={open}
                    >
                        <Icons.ChevronRight className="et-studio-panel-group__chevron" aria-hidden />
                        <h3 className="et-studio-h3">
                            <span className="et-studio-h3__text">{title}</span>
                            {mark ? <span className="et-studio-field__mark">{mark}</span> : null}
                        </h3>
                        {trail ? <span className="et-studio-panel-group__trail">{trail}</span> : null}
                    </button>
                    {hint ? <StudioHint text={hint} /> : null}
                </div>
                {actions ? (
                    <div
                        className="et-studio-panel-group__actions"
                        onClick={(e) => e.stopPropagation()}
                        onKeyDown={(e) => e.stopPropagation()}
                        role="presentation"
                    >
                        {actions}
                    </div>
                ) : null}
            </div>
            <div
                className="et-studio-panel-group__body"
                hidden={!open}
                aria-hidden={!open}
            >
                {children}
            </div>
        </Tag>
    );
}
