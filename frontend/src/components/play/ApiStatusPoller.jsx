import { useEffect } from 'react';
import { useBootstrap } from '../../context/BootstrapProvider';
import { API_BASE } from '../../utils/apiBase';

/** Poll Groq/rate-limit status without re-rendering the play shell when unchanged. */
export default function ApiStatusPoller({ enabled }) {
    const { setApiStatus } = useBootstrap();

    useEffect(() => {
        if (!enabled) return undefined;
        const poll = () => {
            if (document.hidden) return;
            fetch(`${API_BASE}/api/api_status`)
                .then((res) => res.json())
                .then((data) => {
                    setApiStatus((prev) => {
                        const cd = data?.cursor_dev;
                        const pcd = prev?.cursor_dev;
                        const cdSame = (
                            pcd?.calls === cd?.calls
                            && pcd?.total_tokens === cd?.total_tokens
                            && pcd?.errors === cd?.errors
                            && pcd?.last_call_ms === cd?.last_call_ms
                        );
                        if (prev?.groq === data?.groq && prev?.reset_time === data?.reset_time && cdSame) {
                            return prev;
                        }
                        return data;
                    });
                })
                .catch(() => {
                    setApiStatus((prev) => (
                        prev?.groq === 'OFFLINE' && prev?.reset_time === ''
                            ? prev
                            : { groq: 'OFFLINE', reset_time: '' }
                    ));
                });
        };
        poll();
        const id = setInterval(poll, 10000);
        const onVisible = () => { if (!document.hidden) poll(); };
        document.addEventListener('visibilitychange', onVisible);
        return () => {
            clearInterval(id);
            document.removeEventListener('visibilitychange', onVisible);
        };
    }, [enabled, setApiStatus]);

    return null;
}
