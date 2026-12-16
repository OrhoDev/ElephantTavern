/** In-app mark (transparent). OS / favicon keep /icon.png with the brown plate. */
export default function AppLogo({ size = 28, className = '', alt = 'ElephantTavern' }) {
    return (
        <img
            src="/icon-mark.png"
            alt={alt}
            width={size}
            height={size}
            className={['et-app-logo', className].filter(Boolean).join(' ')}
            decoding="async"
        />
    );
}
