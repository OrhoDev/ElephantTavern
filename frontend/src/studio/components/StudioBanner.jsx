import { Icons } from '../../components/ui/Icons';

const ICONS = {
    ok: Icons.CheckCircle,
    err: Icons.AlertCircle,
    warn: Icons.AlertTriangle,
    integrity: Icons.AlertTriangle,
    info: Icons.Info,
};

export default function StudioBanner({ variant = 'info', children, className = '' }) {
    const Icon = ICONS[variant] || ICONS.info;
    return (
        <div className={`et-studio-banner et-studio-banner--${variant} ${className}`.trim()} role="status">
            <Icon className="et-studio-banner__icon" aria-hidden />
            <div className="et-studio-banner__body">{children}</div>
        </div>
    );
}
