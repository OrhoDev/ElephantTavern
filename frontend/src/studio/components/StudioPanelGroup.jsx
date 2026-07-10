import { useState } from 'react';
import { Icons } from '../../components/ui/Icons';

export default function StudioPanelGroup({
    title,
    flush = false,
    nested = false,
    row = false,
    rowLg = false,
    defaultOpen = true,
    open: controlledOpen,
    onOpenChange,
    trail = null,
    actions = null,
    className = '',
    children,
}) {
    const [internalOpen, setInternalOpen] = useState(defaultOpen);
    const isControlled = controlledOpen !== undefined;
    const open = isControlled ? controlledOpen : internalOpen;

    const toggle = () => {
        const next = !open;
        if (onOpenChange) onOpenChange(next);
        else setInternalOpen(next);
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
        <Tag className={rootCls}>
            <div className="et-studio-panel-group__head-row">
                <button
                    type="button"
                    className="et-studio-panel-group__head"
                    onClick={toggle}
                    aria-expanded={open}
                >
                    <Icons.ChevronRight className="et-studio-panel-group__chevron" aria-hidden />
                    <h3 className="et-studio-h3">{title}</h3>
                    {trail ? <span className="et-studio-panel-group__trail">{trail}</span> : null}
                </button>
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
