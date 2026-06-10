import { Icons } from '../../components/ui/Icons';

export default function CoverUpload({
    apiBase,
    worldId,
    coverUrl,
    onCoverSaved,
}) {
    const src = coverUrl && (coverUrl.startsWith('http') || coverUrl.startsWith('data:'))
        ? coverUrl
        : coverUrl
            ? `${apiBase.replace(/\/$/, '')}${coverUrl.startsWith('/') ? '' : '/'}${coverUrl}`
            : '';

    return (
        <div className="et-studio-portrait et-studio-portrait--world">
            <label className="et-studio-portrait__drop">
                {src ? (
                    <img src={src} alt="" className="et-studio-portrait__img" />
                ) : (
                    <div className="et-studio-portrait__placeholder">
                        <span className="et-studio-portrait__initials">Cover</span>
                    </div>
                )}
                <input
                    type="file"
                    accept="image/png,image/jpeg,image/webp"
                    className="et-studio-portrait__input"
                    onChange={async (e) => {
                        const f = e.target.files?.[0];
                        e.target.value = '';
                        if (!f || !worldId) return;
                        const fd = new FormData();
                        fd.append('file', f);
                        fd.append('world_id', worldId);
                        const res = await fetch(`${apiBase.replace(/\/$/, '')}/api/studio/world/cover`, {
                            method: 'POST',
                            body: fd,
                        });
                        if (!res.ok) return;
                        const d = await res.json();
                        if (d.cover_url) onCoverSaved?.(d.cover_url);
                    }}
                />
                {src ? (
                    <button
                        type="button"
                        className="et-studio-portrait__clear"
                        onClick={() => onCoverSaved?.('')}
                        title="Clear cover"
                        aria-label="Clear cover image"
                    >
                        <Icons.X aria-hidden />
                    </button>
                ) : null}
            </label>
        </div>
    );
}
