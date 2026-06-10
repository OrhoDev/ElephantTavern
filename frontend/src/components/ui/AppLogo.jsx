/** App mark - served from /public/icon.png */
export default function AppLogo({ size = 28, className = '', alt = 'ElephantTavern' }) {
    return (
        <img
            src="/icon.png"
            alt={alt}
            width={size}
            height={size}
            className={['et-app-logo', className].filter(Boolean).join(' ')}
            decoding="async"
        />
    );
}
