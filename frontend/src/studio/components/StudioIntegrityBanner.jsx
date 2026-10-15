import GhostButton from '../../components/ui/GhostButton';
import StudioBanner from './StudioBanner';
import { canFixLintIssue, lintFixLabel } from '../lintFixes';

export default function StudioIntegrityBanner({
    issues = [],
    onFix,
    busy = false,
    titleSuffix = '',
}) {
    const errors = (issues || []).filter((i) => i.severity === 'error');
    if (!errors.length) return null;

    const deduped = Array.from(
        new Map(
            errors.map((issue, idx) => [
                `${issue.code}:${issue.char_id || ''}:${issue.technique_id || issue.item_id || ''}:${issue.message || ''}:${idx}`,
                issue,
            ]),
        ).values(),
    );

    return (
        <StudioBanner variant="integrity">
            <div className="et-studio-integrity">
                <div className="et-studio-integrity__head">
                    {errors.length}
                    {' '}
                    integrity issue(s)
                    {titleSuffix ? ` ${titleSuffix}` : ''}
                </div>
                <ul className="et-studio-integrity__list">
                    {deduped.map((issue, idx) => (
                        <li key={`${issue.code}-${issue.message}-${idx}`} className="et-studio-integrity__row">
                            <span className="et-studio-integrity__msg">{issue.message}</span>
                            {canFixLintIssue(issue) && onFix ? (
                                <GhostButton
                                    type="button"
                                    className="et-studio-lint-fix-btn"
                                    disabled={busy}
                                    onClick={() => onFix(issue)}
                                >
                                    {lintFixLabel(issue)}
                                </GhostButton>
                            ) : null}
                        </li>
                    ))}
                </ul>
            </div>
        </StudioBanner>
    );
}
