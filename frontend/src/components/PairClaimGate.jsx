import { useCallback, useEffect, useState } from 'react';
import { API_BASE } from '../utils/apiBase';
import {
    pairingRequiredHere,
    pairCodeFromLocation,
    readPairToken,
    stripPairFromUrl,
    writePairToken,
} from '../utils/pairToken';
import { setBootSplashVisible } from '../utils/bootSplash';
import PrimaryButton from './ui/PrimaryButton';
import './phoneAccess.css';

function onCleartextLan() {
    if (typeof window === 'undefined') return false;
    return window.location.protocol !== 'https:' && pairingRequiredHere();
}

export default function PairClaimGate({ children }) {
    const needed = pairingRequiredHere();
    const [ready, setReady] = useState(() => !needed || Boolean(readPairToken()));
    const [code, setCode] = useState(() => pairCodeFromLocation());
    const [busy, setBusy] = useState(false);
    const [error, setError] = useState('');
    const [tls, setTls] = useState(false);
    const [httpsRequired, setHttpsRequired] = useState(false);
    const [statusKnown, setStatusKnown] = useState(() => !needed);

    const blockedCleartext = needed && httpsRequired && onCleartextLan();

    const claim = useCallback(async (raw, requireHttps) => {
        if (requireHttps && onCleartextLan()) {
            setError(
                'This page is HTTP. Scan the HTTPS QR from Settings → Phone so the pairing code cannot be intercepted on Wi-Fi.',
            );
            return;
        }
        const trimmed = String(raw || '').trim().toUpperCase().replace(/[\s-]/g, '');
        if (!trimmed) {
            setError('Enter the code from Settings → Phone on the computer.');
            return;
        }
        setBusy(true);
        setError('');
        try {
            const r = await fetch(`${API_BASE}/api/pair/claim`, {
                method: 'POST',
                credentials: 'same-origin',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ code: trimmed }),
            });
            const data = await r.json().catch(() => null);
            if (String(data?.detail || '') === 'HTTPS required') {
                setError(
                    'This page is HTTP. Scan the HTTPS QR from Settings → Phone so the pairing code cannot be intercepted on Wi-Fi.',
                );
                return;
            }
            const token = String(data?.device_token || '').trim();
            if (!token) {
                setError('Invalid or expired code. Generate a new one on the computer.');
                return;
            }
            writePairToken(token);
            stripPairFromUrl();
            setReady(true);
        } catch {
            setError('Could not reach the engine. Same Wi-Fi?');
        } finally {
            setBusy(false);
        }
    }, []);

    useEffect(() => {
        if (!needed || ready) return undefined;
        let cancelled = false;
        fetch(`${API_BASE}/api/pair/status`)
            .then((r) => (r.ok ? r.json() : null))
            .then((data) => {
                if (cancelled) return;
                const requireHttps = Boolean(data?.https_required);
                setTls(Boolean(data?.tls));
                setHttpsRequired(requireHttps);
                setStatusKnown(true);
                const fromUrl = pairCodeFromLocation();
                if (fromUrl) setCode(fromUrl);
                if (requireHttps && onCleartextLan()) {
                    setError(
                        'This page is HTTP. Scan the HTTPS QR from Settings → Phone so the pairing code cannot be intercepted on Wi-Fi.',
                    );
                    return;
                }
                if (fromUrl) void claim(fromUrl, requireHttps);
            })
            .catch(() => {
                if (!cancelled) setStatusKnown(true);
            });
        return () => {
            cancelled = true;
        };
    }, [needed, ready, claim]);

    const showPairUi = needed && !ready;

    useEffect(() => {
        if (showPairUi) setBootSplashVisible(false);
    }, [showPairUi]);

    if (!showPairUi) return children;

    const trustOnHttps = tls && typeof window !== 'undefined' && window.location.protocol === 'https:';

    return (
        <div className="app-shell app-shell--setup et-pair-gate" data-ambient="home">
            <div className="setup-card et-pair-gate__panel">
                <h1 className="setup-screen-title">Pair this phone</h1>
                <p className="et-ms-keys-hint">
                    Scan the QR in Settings → Phone on the computer, or type the code.
                </p>
                {blockedCleartext ? (
                    <p className="et-ms-keys-hint et-ms-keys-hint--warn">
                        Pairing over HTTP is blocked. Use the encrypted QR (https) from the computer.
                    </p>
                ) : null}
                <form
                    className="et-pair-gate__form"
                    onSubmit={(e) => {
                        e.preventDefault();
                        void claim(code, httpsRequired);
                    }}
                >
                    <input
                        className="et-ms-input et-pair-gate__input"
                        value={code}
                        onChange={(e) => setCode(e.target.value.toUpperCase())}
                        autoCapitalize="characters"
                        autoCorrect="off"
                        spellCheck={false}
                        aria-label="Pairing code"
                        disabled={busy || blockedCleartext || !statusKnown}
                    />
                    <PrimaryButton type="submit" disabled={busy || blockedCleartext || !statusKnown}>
                        {busy ? 'Pairing…' : 'Pair'}
                    </PrimaryButton>
                </form>
                {error ? <p className="et-ms-keys-hint et-ms-keys-hint--warn">{error}</p> : null}
                {trustOnHttps ? (
                    <p className="et-ms-keys-hint">
                        <a
                            className="et-pair-gate__trust"
                            href={
                                /iPad|iPhone|iPod/i.test(navigator.userAgent)
                                    ? `${API_BASE}/api/pair/ca.mobileconfig`
                                    : `${API_BASE}/api/pair/ca.crt`
                            }
                        >
                            Trust this computer
                        </a>
                    </p>
                ) : null}
            </div>
        </div>
    );
}
