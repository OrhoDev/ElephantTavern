import { Icons } from '../../components/ui/Icons';
import { useNotifications } from '../../context/NotificationContext';
import { initialsFromLabel } from '../../utils/initials';

function sanitizedPortraitRaw(raw) {
    const s = String(raw || '').trim();
    if (!s || /via\.placeholder\.com|placehold\.co/i.test(s)) return '';
    return s;
}

export default function PortraitUpload({
    apiBase,
    worldId,
    charId,
    portraitUrl,
    name,
    isCardPortrait,
    onPortraitSaved,
}) {
    const { notify } = useNotifications();
    const initials = initialsFromLabel(name);

    const raw = sanitizedPortraitRaw(portraitUrl);
    const src =
        raw && (raw.startsWith('http') || raw.startsWith('data:'))
            ? raw
            : raw
              ? `${apiBase.replace(/\/$/, '')}${raw.startsWith('/') ? '' : '/'}${raw}`
              : '';

    if (isCardPortrait && src) {
        return (
            <div className="et-studio-portrait et-studio-portrait--card">
                <img src={src} alt="" className="et-studio-portrait__img" />
                <span className="et-studio-portrait__note">From card</span>
            </div>
        );
    }

    return (
        <div className="et-studio-portrait">
            <label className="et-studio-portrait__drop">
                {src ? (
                    <div>
                        <img src={src} alt="" className="et-studio-portrait__img" />
                        <button
                            type="button"
                            className="et-studio-portrait__clear"
                            onClick={async (e) => {
                                e.preventDefault();
                                e.stopPropagation();
                                if (!charId) return;
                                const params = new URLSearchParams({ char_id: charId });
                                if (worldId && worldId !== 'standalone') params.set('world_id', worldId);
                                try {
                                    const res = await fetch(
                                        `${apiBase.replace(/\/$/, '')}/api/studio/portrait?${params}`,
                                        { method: 'DELETE' },
                                    );
                                    if (!res.ok) {
                                        notify(await res.text() || `Could not remove portrait (${res.status})`, 'error');
                                        return;
                                    }
                                    onPortraitSaved?.('');
                                } catch (err) {
                                    notify(String(err?.message || err), 'error');
                                }
                            }}
                            title="Clear portrait"
                            aria-label="Clear portrait image"
                        >
                            <Icons.X aria-hidden />
                        </button>
                    </div>
                ) : (
                    <span className="et-studio-portrait__initials">{initials}</span>
                )}
                <input
                    type="file"
                    accept="image/*"
                    className="et-studio-portrait__input"
                    onChange={async (e) => {
                        const f = e.target.files?.[0];
                        e.target.value = '';
                        if (!f || !worldId || !charId) return;
                        const fd = new FormData();
                        fd.append('file', f);
                        fd.append('world_id', worldId);
                        fd.append('char_id', charId);
                        try {
                            const res = await fetch(`${apiBase.replace(/\/$/, '')}/api/studio/portrait`, {
                                method: 'POST',
                                body: fd,
                            });
                            if (!res.ok) {
                                notify(await res.text() || `Portrait upload failed (${res.status})`, 'error');
                                return;
                            }
                            const d = await res.json();
                            if (d.portrait_url) {
                                const busted = `${d.portrait_url}${d.portrait_url.includes('?') ? '&' : '?'}t=${Date.now()}`;
                                onPortraitSaved?.(busted);
                                notify('Portrait saved', 'success');
                            }
                        } catch (err) {
                            notify(String(err?.message || err), 'error');
                        }
                    }}
                />
            </label>
            <span className="et-studio-portrait__hint">Square image, at least 256×256.</span>
        </div>
    );
}
