import { useCallback, useEffect, useState } from 'react';
import GhostButton from './ui/GhostButton';
import { isHostBrowser, readPairToken } from '../utils/pairToken';
import './phoneAccess.css';

function pagePort() {
    const raw = String(window.location.port || '').trim();
    if (raw) return raw;
    return window.location.protocol === 'https:' ? '443' : '80';
}

function remainingMs(expiresAt) {
    const end = Number(expiresAt) * 1000;
    if (!Number.isFinite(end) || end <= 0) return 0;
    return Math.max(0, end - Date.now());
}

export default function PhoneAccess({ apiBase }) {
    const base = String(apiBase || '').replace(/\/$/, '');
    const [info, setInfo] = useState(null);
    const [pair, setPair] = useState(null);
    const [devices, setDevices] = useState([]);
    const [copied, setCopied] = useState(false);
    const [remotePaired, setRemotePaired] = useState(false);
    const [rotating, setRotating] = useState(false);
    const hostBrowser = isHostBrowser();

    useEffect(() => {
        if (hostBrowser) {
            setRemotePaired(false);
            return;
        }
        const token = readPairToken();
        if (!token) {
            setRemotePaired(false);
            return;
        }
        let cancelled = false;
        fetch(`${base}/api/pair/status`)
            .then((r) => (r.ok ? r.json() : null))
            .then((data) => {
                if (!cancelled) setRemotePaired(Boolean(data?.paired));
            })
            .catch(() => {
                if (!cancelled) setRemotePaired(false);
            });
        return () => {
            cancelled = true;
        };
    }, [base, hostBrowser]);

    const refresh = useCallback(async () => {
        const port = pagePort();
        try {
            const [lanRes, codeRes, devRes] = await Promise.all([
                fetch(`${base}/api/lan?port=${encodeURIComponent(port)}`),
                fetch(`${base}/api/pair/code`, {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ page_port: Number(port) || 0 }),
                }),
                fetch(`${base}/api/pair/devices`),
            ]);
            setInfo(lanRes.ok ? await lanRes.json() : null);
            setPair(codeRes.ok ? await codeRes.json() : null);
            const d = devRes.ok ? await devRes.json() : null;
            setDevices(Array.isArray(d?.devices) ? d.devices : []);
        } catch {
            setInfo(null);
            setPair(null);
            setDevices([]);
        }
    }, [base]);

    useEffect(() => {
        if (!hostBrowser || remotePaired) return undefined;
        void refresh();
        return undefined;
    }, [refresh, hostBrowser, remotePaired]);

    useEffect(() => {
        if (!pair?.expires_at) return undefined;
        const delay = remainingMs(pair.expires_at);
        if (delay <= 0) return undefined;
        const t = window.setTimeout(() => void refresh(), delay);
        return () => window.clearTimeout(t);
    }, [pair?.expires_at, refresh]);

    const claimUrl = String(pair?.claim_url || info?.primary_url || '').trim();
    const listening = Boolean(info?.listening ?? info?.reachable);
    const loopbackEngine = Boolean(info) && !info.listen_all && info.page_port === info.engine_port;
    const encrypted = Boolean(pair?.tls ?? info?.tls);
    const qrSrc = pair?.qr_data_uri || info?.qr_data_uri || '';
    const ttlLeft = remainingMs(pair?.expires_at);

    const copyUrl = useCallback(async () => {
        if (!claimUrl) return;
        try {
            await navigator.clipboard.writeText(claimUrl);
            setCopied(true);
            window.setTimeout(() => setCopied(false), 1600);
        } catch {
            setCopied(false);
        }
    }, [claimUrl]);

    const revoke = useCallback(
        async (id) => {
            await fetch(`${base}/api/pair/devices/${encodeURIComponent(id)}`, { method: 'DELETE' });
            await refresh();
        },
        [base, refresh],
    );

    const rotateAll = useCallback(async () => {
        setRotating(true);
        try {
            await fetch(`${base}/api/pair/rotate`, { method: 'POST' });
            await refresh();
        } finally {
            setRotating(false);
        }
    }, [base, refresh]);

    if (!hostBrowser && remotePaired) {
        return (
            <div className="et-phone-access">
                <section className="et-ms-panel">
                    <p className="et-ms-keys-hint">This device is already paired to the computer.</p>
                </section>
            </div>
        );
    }

    return (
        <div className="et-phone-access">
            <section className="et-ms-panel" data-et-tour="settings-phone">
                {!info ? (
                    <p className="et-ms-keys-hint">Checking this network…</p>
                ) : !info.primary_url ? (
                    <p className="et-ms-keys-hint et-ms-keys-hint--warn">
                        No Wi-Fi address found. Join a network, then reopen Settings.
                    </p>
                ) : (
                    <div className="et-phone-access__row">
                        {qrSrc ? (
                            <img
                                className={`et-phone-access__qr ${listening ? '' : 'is-stale'}`.trim()}
                                src={qrSrc}
                                alt="Pairing QR code"
                            />
                        ) : null}
                        <div className="et-phone-access__body">
                            <p className="et-phone-access__lead">
                                Scan the QR code or open the link on your phone.
                            </p>
                            {encrypted ? (
                                <p className="et-ms-keys-hint">
                                    Encrypted HTTPS link — the pairing code is not sent over plain Wi-Fi.
                                    Continue past the phone&apos;s certificate warning, or install Certificate / iOS
                                    profile first. Pairing lasts 14 days.
                                </p>
                            ) : (
                                <p className="et-ms-keys-hint et-ms-keys-hint--warn">
                                    This link is HTTP. Anyone on this Wi-Fi can read the pairing code. Use the
                                    desktop app for encrypted pairing.
                                </p>
                            )}
                            {pair?.code ? (
                                <p className="et-phone-access__code" aria-label="Pairing code">
                                    {pair.code}
                                </p>
                            ) : null}
                            {pair?.expires_at ? (
                                <div
                                    className="et-phone-access__ttl"
                                    role="progressbar"
                                    aria-label="Time left on this code"
                                    aria-valuemin={0}
                                    aria-valuemax={Number(pair.ttl_sec) || 480}
                                    aria-valuenow={Math.ceil(ttlLeft / 1000)}
                                >
                                    <div
                                        key={pair.expires_at}
                                        className="et-phone-access__ttl-fill"
                                        style={{ animationDuration: `${ttlLeft}ms` }}
                                    />
                                </div>
                            ) : null}
                            <div className="et-phone-access__url">
                                <input
                                    className="et-ms-input et-phone-access__input"
                                    aria-label="Pairing link"
                                    readOnly
                                    value={claimUrl}
                                    onFocus={(e) => e.target.select()}
                                />
                                <GhostButton className="et-phone-access__copy" onClick={copyUrl}>
                                    {copied ? 'Copied' : 'Copy'}
                                </GhostButton>
                            </div>
                            <div className="et-phone-access__actions">
                                <GhostButton
                                    type="button"
                                    className="et-phone-access__new"
                                    onClick={() => void refresh()}
                                >
                                    New code
                                </GhostButton>
                                {encrypted ? (
                                    <>
                                        <GhostButton
                                            type="button"
                                            className="et-phone-access__new"
                                            onClick={() => {
                                                window.open(`${base}/api/pair/ca.mobileconfig`, '_blank');
                                            }}
                                        >
                                            iOS profile
                                        </GhostButton>
                                        <GhostButton
                                            type="button"
                                            className="et-phone-access__new"
                                            onClick={() => {
                                                window.open(`${base}/api/pair/ca.crt`, '_blank');
                                            }}
                                        >
                                            Certificate
                                        </GhostButton>
                                    </>
                                ) : null}
                                <GhostButton
                                    type="button"
                                    className="et-phone-access__rotate"
                                    disabled={rotating}
                                    onClick={() => void rotateAll()}
                                >
                                    {rotating ? 'Revoking…' : 'Revoke all phones'}
                                </GhostButton>
                            </div>
                                {!listening ? (
                                <p className="et-ms-keys-hint et-ms-keys-hint--warn">
                                    {loopbackEngine
                                        ? 'Not sharing on Wi-Fi. Use the desktop app, then scan again.'
                                        : 'Nothing answering on that address. Restart the app.'}
                                </p>
                            ) : null}
                            {devices.length ? (
                                <ul className="et-phone-access__devices">
                                    {devices.map((d) => (
                                        <li key={d.id}>
                                            <span>Paired device</span>
                                            <GhostButton type="button" onClick={() => void revoke(d.id)}>
                                                Revoke
                                            </GhostButton>
                                        </li>
                                    ))}
                                </ul>
                            ) : null}
                        </div>
                    </div>
                )}
            </section>
        </div>
    );
}
