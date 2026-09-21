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

export default function PairClaimGate({ children }) {
    const needed = pairingRequiredHere();
    const [ready, setReady] = useState(() => !needed || Boolean(readPairToken()));
    const [code, setCode] = useState(() => pairCodeFromLocation());
    const [busy, setBusy] = useState(false);
    const [error, setError] = useState('');
    const [tls, setTls] = useState(false);

    const claim = useCallback(async (raw) => {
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
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ code: trimmed }),
            });
            const data = r.ok ? await r.json() : null;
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
        const fromUrl = pairCodeFromLocation();
        if (fromUrl) {
            setCode(fromUrl);
            void claim(fromUrl);
        }
        let cancelled = false;
        fetch(`${API_BASE}/api/pair/status`)
            .then((r) => (r.ok ? r.json() : null))
            .then((data) => {
                if (!cancelled) setTls(Boolean(data?.tls));
            })
            .catch(() => {});
        return () => {
            cancelled = true;
        };
    }, [needed, ready, claim]);

    const showPairUi = needed && !ready;

    useEffect(() => {
        if (showPairUi) setBootSplashVisible(false);
    }, [showPairUi]);

    if (!showPairUi) return children;

    return (
        <div className="app-shell app-shell--setup et-pair-gate" data-ambient="home">
            <div className="setup-card et-pair-gate__panel">
                <h1 className="setup-screen-title">Pair this phone</h1>
                <p className="et-ms-keys-hint">
                    Scan the QR in Settings → Phone on the computer, or type the code.
                </p>
                <form
                    className="et-pair-gate__form"
                    onSubmit={(e) => {
                        e.preventDefault();
                        void claim(code);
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
                        disabled={busy}
                    />
                    <PrimaryButton type="submit" disabled={busy}>
                        {busy ? 'Pairing…' : 'Pair'}
                    </PrimaryButton>
                </form>
                {error ? <p className="et-ms-keys-hint et-ms-keys-hint--warn">{error}</p> : null}
                {tls ? (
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
