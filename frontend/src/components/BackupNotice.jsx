import { useEffect, useState } from 'react';
import GhostButton from './ui/GhostButton';
import ModalCloseButton from './ui/ModalCloseButton';
import { isHostBrowser } from '../utils/pairToken';
import { backupProblem, storyCount } from '../utils/backups';
import './backupsPanel.css';

/** On Home: a damaged stories file, a backup that failed, or a restore that is waiting or done. */
export default function BackupNotice({ apiBase, onOpen }) {
    const base = String(apiBase || '').replace(/\/$/, '');
    const [info, setInfo] = useState(null);

    useEffect(() => {
        if (!isHostBrowser()) return undefined;
        let cancelled = false;
        fetch(`${base}/api/backups`)
            .then((r) => (r.ok ? r.json() : null))
            .then((data) => { if (!cancelled) setInfo(data); })
            .catch(() => {});
        return () => { cancelled = true; };
    }, [base]);

    const dismiss = () => {
        setInfo(null);
        fetch(`${base}/api/backups/dismiss`, { method: 'POST' }).catch(() => {});
    };

    const problem = backupProblem(info);
    if (problem) {
        return (
            <div className="et-home-banner et-home-banner--err" role="alert">
                {problem}
                <GhostButton type="button" className="et-home-shelf__refresh et-backups__open" onClick={onOpen}>
                    Open backups
                </GhostButton>
                <ModalCloseButton className="et-home-banner__dismiss" label="Dismiss" onClick={dismiss} />
            </div>
        );
    }
    if (info?.restore) {
        return (
            <div className="et-home-banner et-home-banner--warn" role="status">
                Close ElephantTavern and open it again to finish bringing back your backup.
                <GhostButton type="button" className="et-home-shelf__refresh et-backups__open" onClick={onOpen}>
                    Open backups
                </GhostButton>
            </div>
        );
    }
    if (info?.restored) {
        return (
            <div className="et-home-banner et-home-banner--warn" role="status">
                Your backup is back, with {storyCount(info.restored.stories)}.
                <ModalCloseButton className="et-home-banner__dismiss" label="Dismiss" onClick={dismiss} />
            </div>
        );
    }
    return null;
}
