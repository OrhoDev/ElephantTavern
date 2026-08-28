import { Icons } from '../../components/ui/Icons';

export default function CoverUpload({
    apiBase,
    worldId,
    coverUrl,
    onCoverSaved,
    notify,
    disabled = false,
    disabledHint = 'Save the world before uploading a cover.',
}) {
    const base = apiBase.replace(/\/$/, '');
    const raw = String(coverUrl || '').trim();
    const src =
        raw && (raw.startsWith('http') || raw.startsWith('data:'))
            ? raw
            : raw
              ? `${base}${raw.startsWith('/') ? '' : '/'}${raw}`
              : '';

    const uploadCover = async (file) => {
        if (!file || !worldId || disabled) return;
        const fd = new FormData();
        fd.append('file', file);
        fd.append('world_id', worldId);
        try {
            const res = await fetch(`${base}/api/studio/world/cover`, {
                method: 'POST',
                body: fd,
            });
            const txt = await res.text();
            if (!res.ok) {
                notify?.(txt || `Cover upload failed (${res.status})`, 'error');
                return;
            }
            let d = {};
            try {
                d = JSON.parse(txt);
            } catch {
                /* ignore */
            }
            if (d.cover_url) {
                const busted = `${d.cover_url}${d.cover_url.includes('?') ? '&' : '?'}v=${Date.now()}`;
                onCoverSaved?.(busted);
                notify?.('Cover image saved', 'success');
            }
        } catch (e) {
            notify?.(String(e), 'error');
        }
    };

    const clearCover = async () => {
        if (!worldId || disabled) return;
        try {
            const res = await fetch(
                `${base}/api/studio/world/cover?world_id=${encodeURIComponent(worldId)}`,
                { method: 'DELETE' },
            );
            if (!res.ok) {
                const txt = await res.text();
                notify?.(txt || `Could not remove cover (${res.status})`, 'error');
                return;
            }
            onCoverSaved?.('');
            notify?.('Cover removed', 'success');
        } catch (e) {
            notify?.(String(e), 'error');
        }
    };

    return (
        <div className="et-studio-portrait et-studio-portrait--world">
            <label
                className={`et-studio-portrait__drop${disabled ? ' et-studio-portrait__drop--disabled' : ''}`}
                title={disabled ? disabledHint : 'Upload world cover'}
            >
                {src ? (
                    <div className="et-studio-portrait__frame">
                        <img src={src} alt="" className="et-studio-portrait__img" />
                        {!disabled ? (
                            <button
                                type="button"
                                className="et-studio-portrait__clear"
                                onClick={(e) => {
                                    e.preventDefault();
                                    e.stopPropagation();
                                    void clearCover();
                                }}
                                title="Remove cover"
                                aria-label="Remove cover image"
                            >
                                <Icons.X aria-hidden />
                            </button>
                        ) : null}
                    </div>
                ) : (
                    <div className="et-studio-portrait__placeholder">
                        <span className="et-studio-portrait__initials">Cover</span>
                    </div>
                )}
                {!disabled ? (
                    <input
                        type="file"
                        accept="image/png,image/jpeg,image/webp,image/gif"
                        className="et-studio-portrait__input"
                        onChange={(e) => {
                            const f = e.target.files?.[0];
                            e.target.value = '';
                            void uploadCover(f);
                        }}
                    />
                ) : null}
            </label>
            {disabled ? (
                <span className="et-studio-portrait__hint">{disabledHint}</span>
            ) : (
                <span className="et-studio-portrait__hint">Square image, at least 256×256.</span>
            )}
        </div>
    );
}
