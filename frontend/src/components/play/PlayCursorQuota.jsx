import { useBootstrap } from '../../context/BootstrapProvider';

/** Session Cursor SDK token tally (dev fallback backend). */
export default function PlayCursorQuota() {
    const { apiStatus } = useBootstrap();
    const cd = apiStatus?.cursor_dev;
    if (!cd?.configured) return null;
    const calls = Number(cd.calls || 0);
    const tot = Number(cd.total_tokens || 0);
    const err = Number(cd.errors || 0);
    const analyst = cd.by_task?.analyst;
    const narrator = cd.by_task?.narrator;
    const lastMs = Number(cd.last_call_ms || 0);
    return (
        <div
            className="play-cursor-quota"
            title={cd.note || 'Cursor dev LLM session usage'}
        >
            <span className="play-cursor-quota__label">Cursor</span>
            <span>{calls} calls</span>
            <span>{tot.toLocaleString()} tok</span>
            {err > 0 ? <span>{err} err</span> : null}
            {lastMs > 0 ? <span>{(lastMs / 1000).toFixed(0)}s last</span> : null}
            {narrator?.calls ? <span>narr {narrator.total_tokens?.toLocaleString()}</span> : null}
            {analyst?.calls ? <span>an {analyst.total_tokens?.toLocaleString()}</span> : null}
        </div>
    );
}
