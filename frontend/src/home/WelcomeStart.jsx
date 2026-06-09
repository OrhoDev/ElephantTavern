import { useRef, useState } from 'react';
import GhostButton from '../components/ui/GhostButton';
import PrimaryButton from '../components/ui/PrimaryButton';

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


export default function WelcomeStart({
    apiBase,
    onImportComplete,
    loading = false,
    showAdvancedHint = true,
}) {
    const fileRef = useRef(null);
    const [cardPreview, setCardPreview] = useState(null);
    const [cardFile, setCardFile] = useState(null);
    const [cardError, setCardError] = useState('');
    const [cardBusy, setCardBusy] = useState(false);

    const [describeText, setDescribeText] = useState('');
    const [describeResult, setDescribeResult] = useState(null);
    const [describeError, setDescribeError] = useState('');
    const [describeBusy, setDescribeBusy] = useState(false);
    const [advancedOpen, setAdvancedOpen] = useState(false);
    const [playerName, setPlayerName] = useState('');

    const busy = loading || cardBusy || describeBusy;
    const trimmedPlayerName = playerName.trim();
    const hasPlayerName = trimmedPlayerName.length > 0;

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
                player_name: trimmedPlayerName,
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
            player_name: trimmedPlayerName,
        });
    };

    const pv = cardPreview?.preview || {};

    return (
        <section className="et-home-welcome" aria-labelledby="et-home-welcome-title">
            <p id="et-home-welcome-title" className="et-home-welcome__lead">
                Import a card or describe someone new — start chatting right away.
            </p>

            <label className="et-home-deploy-scene-label" htmlFor="et-welcome-player-name">
                Your name
            </label>
            <input
                id="et-welcome-player-name"
                type="text"
                className="et-home-deploy-search et-home-deploy-scene-input"
                value={playerName}
                onChange={(e) => setPlayerName(e.target.value)}
                placeholder="How should they address you?"
                autoComplete="nickname"
                disabled={busy}
            />

            <div className="et-first-run-grid et-home-welcome__grid">
                <section className="et-first-run-panel">
                    <h2 className="et-first-run-panel__title">Import a character card</h2>
                    <input
                        ref={fileRef}
                        type="file"
                        accept=".png,.json,image/png,application/json"
                        className="et-sr-only"
                        onChange={onFileChange}
                    />
                    <PrimaryButton type="button" className="setup-btn" onClick={pickCard} disabled={busy}>
                        Choose file…
                    </PrimaryButton>
                    {cardError ? <p className="et-first-run-error">{cardError}</p> : null}
                    {cardPreview ? (
                        <div className="et-first-run-preview">
                            <p>
                                <strong>{pv.name || 'Character'}</strong>
                            </p>
                            {pv.scenario ? <p className="setup-sub">{String(pv.scenario).slice(0, 280)}</p> : null}
                            {pv.personality ? <p className="setup-sub">{String(pv.personality).slice(0, 200)}</p> : null}
                            <PrimaryButton type="button" className="setup-btn" onClick={confirmCard} disabled={busy || !hasPlayerName}>
                                Import and start chat
                            </PrimaryButton>
                        </div>
                    ) : null}
                </section>

                <section className="et-first-run-panel">
                    <h2 className="et-first-run-panel__title">Describe a character</h2>
                    <textarea
                        className="et-first-run-textarea"
                        rows={5}
                        placeholder="e.g. A weary knight who speaks in short sentences and hides a soft spot for stray cats…"
                        value={describeText}
                        onChange={(e) => setDescribeText(e.target.value)}
                        disabled={busy}
                    />
                    <PrimaryButton
                        type="button"
                        className="setup-btn"
                        onClick={runDescribe}
                        disabled={busy || !describeText.trim()}
                    >
                        {describeBusy ? 'Generating…' : 'Generate character'}
                    </PrimaryButton>
                    {describeError ? <p className="et-first-run-error">{describeError}</p> : null}
                    {describeResult?.character ? (
                        <div className="et-first-run-preview">
                            <p>
                                <strong>{describeResult.character.name}</strong>
                            </p>
                            {(describeResult.warnings || []).length ? (
                                <p className="setup-sub">{describeResult.warnings.join(' · ')}</p>
                            ) : null}
                            <PrimaryButton type="button" className="setup-btn" onClick={startFromDescribe} disabled={busy || !hasPlayerName}>
                                Start chat
                            </PrimaryButton>
                        </div>
                    ) : null}
                </section>
            </div>

            {showAdvancedHint ? (
                <div className="et-home-welcome__advanced">
                    <GhostButton
                        type="button"
                        className="et-home-welcome__advanced-toggle"
                        onClick={() => setAdvancedOpen((o) => !o)}
                        aria-expanded={advancedOpen}
                    >
                        {advancedOpen ? 'Hide' : 'Advanced'}: world-based play
                    </GhostButton>
                    {advancedOpen ? (
                        <p className="et-home-welcome__advanced-copy">
                            For HP, techniques, and inventory rules, pick a world from the shelf below.
                        </p>
                    ) : null}
                </div>
            ) : null}
        </section>
    );
}
