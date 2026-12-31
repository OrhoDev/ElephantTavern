import { useCallback, useEffect, useState } from 'react';
import GhostButton from './ui/GhostButton';
import PrimaryButton from './ui/PrimaryButton';
import { useNotifications } from '../context/NotificationContext';
import { backupProblem, backupWhen, storyCount } from '../utils/backups';
import './backupsPanel.css';

const KIND = {
    daily: 'Daily',
    update: 'Before an update',
    manual: 'Made by you',
    before_restore: 'Before you brought back a backup',
};

function megabytes(bytes) {
    const mb = Number(bytes) / 1024 / 1024;
    if (!Number.isFinite(mb)) return '';
    return mb >= 1024 ? `${(mb / 1024).toFixed(1)} GB` : `${Math.max(1, Math.round(mb))} MB`;
}

export default function BackupsPanel({ apiBase }) {
    const base = String(apiBase || '').replace(/\/$/, '');
    const { notify, confirm } = useNotifications();
    const [info, setInfo] = useState(null);
    const [bytes, setBytes] = useState(null);
    const [busy, setBusy] = useState('');

    const call = useCallback(async (path, options) => {
        const r = await fetch(`${base}/api/backups${path}`, {
            headers: { 'Content-Type': 'application/json' },
            ...options,
        });
        const data = await r.json().catch(() => ({}));
        if (!r.ok) throw new Error(data.error || 'That did not work.');
        setInfo(data);
        if (data.bytes !== undefined) setBytes(data.bytes);
        return data;
    }, [base]);

    const run = useCallback(async (name, work) => {
        setBusy(name);
        try {
            await work();
        } catch (e) {
            notify(e.message || 'That did not work.', 'error');
        } finally {
            setBusy('');
        }
    }, [notify]);

    useEffect(() => { void run('load', () => call('?size=true')); }, [call, run]);

    const post = (path, body) => call(path, { method: 'POST', body: JSON.stringify(body || {}) });

    const backUpNow = () => run('make', async () => {
        const data = await post('');
        notify(data.made?.unchanged ? 'Nothing changed since the last backup.' : 'Backup made.', 'success');
    });

    const restore = async (row, what) => {
        const ok = await confirm({
            title: what === 'all' ? 'Bring back everything?' : 'Bring back the stories?',
            message: what === 'all'
                ? `Stories, worlds, characters and settings go back to ${backupWhen(row.at)}. What you have now is kept as a backup.`
                : `All stories go back to ${backupWhen(row.at)}. Worlds and characters stay as they are. The stories you have now are kept as a backup.`,
            confirmText: 'Bring back',
        });
        if (ok) await run(row.id, () => post('/restore', { id: row.id, what }));
    };

    const remove = async (row) => {
        const ok = await confirm({
            title: 'Delete this backup?',
            message: `The backup from ${backupWhen(row.at)} is deleted for good.`,
            confirmText: 'Delete',
            type: 'danger',
        });
        if (ok) await run(row.id, () => call(`/${encodeURIComponent(row.id)}`, { method: 'DELETE' }));
    };

    if (!info) return <div className="et-backups"><p className="et-ms-keys-hint">{busy ? 'Looking for backups…' : 'Backups are not available.'}</p></div>;

    const problem = backupProblem(info);
    const waiting = info.restore;

    return (
        <div className="et-backups">
            <section className="et-ms-panel">
                {problem ? <p className="et-ms-keys-hint et-ms-keys-hint--warn" role="alert">{problem}</p> : null}
                {waiting ? (
                    <div className="et-backups__waiting" role="status">
                        <p>Close ElephantTavern and open it again to finish bringing back your backup.</p>
                        <GhostButton disabled={Boolean(busy)} onClick={() => run('cancel', () => post('/restore', { cancel: true }))}>
                            Do not bring it back
                        </GhostButton>
                    </div>
                ) : null}
                <p className="et-backups__lead">
                    Once a day, the app copies your stories, worlds, characters and settings. The seven newest
                    daily copies are kept. API keys and phone pairings are not in them.
                </p>
                <div className="et-backups__bar">
                    <label className="et-backups__switch">
                        <input
                            type="checkbox"
                            checked={info.enabled}
                            disabled={Boolean(busy)}
                            onChange={(e) => {
                                const enabled = e.target.checked;
                                void run('settings', () => post('/settings', { enabled }));
                            }}
                        />
                        Back up every day
                    </label>
                    <PrimaryButton type="button" disabled={Boolean(busy)} onClick={backUpNow}>
                        {busy === 'make' ? 'Backing up…' : 'Back up now'}
                    </PrimaryButton>
                </div>
                {info.backups.length ? (
                    <ul className="et-backups__list">
                        {info.backups.map((row) => (
                            <li key={row.id} className="et-backups__row">
                                <span className="et-backups__when">
                                    {backupWhen(row.at)}
                                    <small>{KIND[row.kind] || KIND.manual} · {storyCount(row.stories)}</small>
                                </span>
                                <span className="et-backups__actions">
                                    {row.stories === null ? null : (
                                        <>
                                            <GhostButton disabled={Boolean(busy || waiting)} onClick={() => restore(row, 'stories')}>
                                                Bring back stories
                                            </GhostButton>
                                            {row.kind === 'before_restore' ? null : (
                                                <GhostButton disabled={Boolean(busy || waiting)} onClick={() => restore(row, 'all')}>
                                                    Bring back everything
                                                </GhostButton>
                                            )}
                                        </>
                                    )}
                                    <GhostButton
                                        aria-label={`Delete the backup from ${backupWhen(row.at)}`}
                                        disabled={Boolean(busy || waiting)}
                                        onClick={() => remove(row)}
                                    >
                                        Delete
                                    </GhostButton>
                                </span>
                            </li>
                        ))}
                    </ul>
                ) : <p className="et-ms-keys-hint">No backups yet.</p>}
                <p className="et-ms-keys-hint">
                    The backups are on the same disk as your stories. Copy their folder somewhere else now and then.
                </p>
                <p className="et-ms-data-folder" title={info.folder}>
                    {bytes ? `${megabytes(bytes)} in ` : ''}{info.folder}
                </p>
            </section>
        </div>
    );
}
