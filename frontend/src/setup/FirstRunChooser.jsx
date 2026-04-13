import { useRef, useState } from 'react';

function formatApiDetail(detail) {
    if (detail == null) return '';
    if (typeof detail === 'string') return detail;
    if (Array.isArray(detail)) {
        return detail
            .map((x) => (typeof x === 'object' && x != null && x.msg ? x.msg : JSON.stringify(x)))
            .join(' ');
    }
    return String(detail);
}

export default function FirstRunChooser({ apiBase, onBrowseWorlds, onImportComplete, loading }) {
    const fileRef = useRef(null);
    const [cardPreview, setCardPreview] = useState(null);
    const [cardFile, setCardFile] = useState(null);
    const [cardError, setCardError] = useState('');
    const [cardBusy, setCardBusy] = useState(false);

    const [describeText, setDescribeText] = useState('');
    const [describeResult, setDescribeResult] = useState(null);
    const [describeError, setDescribeError] = useState('');
    const [describeBusy, setDescribeBusy] = useState(false);

    const busy = loading || cardBusy || describeBusy;

    const pickCard = () => fileRef.current?.click();

    const onFileChange = async (e) => {
        const file = e.target.files?.[0];
        e.target.value = '';
        if (!file) return;
        setCardError('');
        setCardPreview(null);
        setCardFile(file);
        setCardBusy(true);
        try {
            const fd = new FormData();
            fd.append('file', file);
            const res = await fetch(`${apiBase}/api/import/preview`, { method: 'POST', body: fd });
            const text = await res.text();
            let data;
            try {
                data = JSON.parse(text);
            } catch {
                data = {};
            }
            if (!res.ok) {
                setCardError(formatApiDetail(data.detail) || text || 'Could not read that file.');
                setCardFile(null);
                return;
            }
            setCardPreview(data);
        } catch (_err) {
            setCardError("Couldn't reach the server.");
            setCardFile(null);
        } finally {
            setCardBusy(false);
        }
    };

    const confirmCard = async () => {
        if (!cardFile) return;
        setCardBusy(true);
        setCardError('');
        const postImport = async (overwrite) => {
            const fd = new FormData();
            fd.append('file', cardFile);
            fd.append('world_id', 'imported');
            if (overwrite) fd.append('overwrite', 'true');
            const res = await fetch(`${apiBase}/api/import/card`, { method: 'POST', body: fd });
            const text = await res.text();
            let data;
            try {
                data = JSON.parse(text);
            } catch {
                data = {};
            }
            return { res, text, data };
        };
        try {
            let { res, text, data } = await postImport(false);
            if (res.status === 409) {
                ({ res, text, data } = await postImport(true));
            }
            if (!res.ok) {
                setCardError(formatApiDetail(data.detail) || text || 'Import failed.');
                return;
            }
            await onImportComplete({
                world: 'imported',
                char_id: data.char_id,
                character: data.character,
                warnings: data.warnings || [],
            });
        } catch (_err) {
            setCardError("Couldn't reach the server.");
        } finally {
            setCardBusy(false);
        }
    };

    const runDescribe = async () => {
        const desc = describeText.trim();
        if (!desc) return;
        setDescribeBusy(true);
        setDescribeError('');
        setDescribeResult(null);
        try {
            const res = await fetch(`${apiBase}/api/import/text`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ description: desc, world_id: 'imported' }),
            });
            const text = await res.text();
            let data;
            try {
                data = JSON.parse(text);
            } catch {
                data = {};
            }
            if (!res.ok) {
                setDescribeError(formatApiDetail(data.detail) || text || 'Generation failed.');
                return;
            }
            setDescribeResult(data);
        } catch (_err) {
            setDescribeError("Couldn't reach the server.");
        } finally {
            setDescribeBusy(false);
        }
    };

    const startFromDescribe = async () => {
        if (!describeResult?.char_id) return;
        await onImportComplete({
            world: 'imported',
            char_id: describeResult.char_id,
            character: describeResult.character,
            warnings: describeResult.warnings || [],
        });
    };

    const pv = cardPreview?.preview || {};

    return (
        <div className="setup-wrap">
            <div className="setup-card setup-card--wide">
                <h1 className="setup-screen-title">How do you want to start?</h1>
                <p className="setup-sub setup-sub--muted">Pick one path. You can always use bundled worlds later from the main menu.</p>

                <div className="et-first-run-grid">
                    <section className="et-first-run-panel">
                        <h2 className="et-first-run-panel__title">Import a character card</h2>
                        <p className="setup-sub">
                            Have a .png character card from SillyTavern or another app? Import it and start immediately.
                        </p>
                        <input
                            ref={fileRef}
                            type="file"
                            accept=".png,.json,image/png,application/json"
                            className="et-sr-only"
                            onChange={onFileChange}
                        />
                        <button type="button" className="setup-btn" onClick={pickCard} disabled={busy}>
                            Choose PNG or JSON…
                        </button>
                        {cardError ? <p className="et-first-run-error">{cardError}</p> : null}
                        {cardPreview ? (
                            <div className="et-first-run-preview">
                                <p>
                                    <strong>{pv.name || 'Character'}</strong>
                                </p>
                                {pv.scenario ? <p className="setup-sub">{String(pv.scenario).slice(0, 280)}</p> : null}
                                {pv.personality ? <p className="setup-sub">{String(pv.personality).slice(0, 200)}</p> : null}
                                <button type="button" className="setup-btn" onClick={confirmCard} disabled={busy}>
                                    Import and start
                                </button>
                            </div>
                        ) : null}
                    </section>

                    <section className="et-first-run-panel">
                        <h2 className="et-first-run-panel__title">Describe a character</h2>
                        <p className="setup-sub">
                            Describe a character in plain English and we&apos;ll set them up (uses your Groq key).
                        </p>
                        <textarea
                            className="et-first-run-textarea"
                            rows={5}
                            value={describeText}
                            onChange={(e) => setDescribeText(e.target.value)}
                            placeholder="A brooding sorcerer who…"
                            disabled={busy}
                        />
                        <button type="button" className="setup-btn" onClick={runDescribe} disabled={busy || !describeText.trim()}>
                            {describeBusy ? 'Generating…' : 'Generate character'}
                        </button>
                        {describeError ? <p className="et-first-run-error">{describeError}</p> : null}
                        {describeResult?.character ? (
                            <div className="et-first-run-preview">
                                <p>
                                    <strong>{describeResult.character.name}</strong>
                                </p>
                                {(describeResult.warnings || []).length ? (
                                    <p className="setup-sub">{describeResult.warnings.join(' · ')}</p>
                                ) : null}
                                <button type="button" className="setup-btn" onClick={startFromDescribe} disabled={busy}>
                                    Start playing
                                </button>
                            </div>
                        ) : null}
                    </section>

                    <section className="et-first-run-panel">
                        <h2 className="et-first-run-panel__title">Browse world packs</h2>
                        <p className="setup-sub">
                            Use an existing world pack (sample worlds, full casts, techniques). Choose this if you want the bundled
                            experience.
                        </p>
                        <button type="button" className="setup-hub-tile et-first-run-browse" onClick={onBrowseWorlds} disabled={busy}>
                            <span className="setup-hub-tile__title">Open main menu</span>
                            <span className="setup-hub-tile__desc">New run, world builder, saved sessions</span>
                        </button>
                    </section>
                </div>
            </div>
        </div>
    );
}
