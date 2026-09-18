/** Lightweight turn feedback above the input — not the Diagnostics wing. */

import { buildPlayTurnProof, proofHasContent } from './turnProofCopy';

export function playRailHintsFromDiagnostics(diagnostics) {
    if (!diagnostics || typeof diagnostics !== 'object') {
        return { diagnostics: false, cast: false };
    }
    const rail = Array.isArray(diagnostics.turn_rail) ? diagnostics.turn_rail : [];
    const occupancy = rail.find((chip) => chip?.id === 'occupancy');
    const cast = Boolean(occupancy?.ran && occupancy?.reason === 'arrived');
    const hasDiag = Boolean(
        diagnostics.analyst_pipeline
        || diagnostics.turn_rail
        || diagnostics.llm_routes
        || diagnostics.memory_retrieval,
    );
    return { diagnostics: hasDiag, cast };
}

/** @deprecated Prefer buildPlayTurnProof. Kept for older call sites. */
export function buildPlayTurnStatusLines(diagnostics) {
    const proof = buildPlayTurnProof(diagnostics);
    return [...(proof.changed || []), ...(proof.remembered || [])];
}

export { buildPlayTurnProof, emptyTurnProof } from './turnProofCopy';

function ProofGroup({ label, lines }) {
    const visible = (lines || []).filter((l) => l && String(l).trim());
    if (!visible.length) return null;
    return (
        <div className="play-turn-status__group">
            <span className="play-turn-status__label">{label}</span>
            {visible.map((line, i) => (
                <span key={`${label}-${i}-${line}`} className="play-turn-status__line">
                    {line}
                </span>
            ))}
        </div>
    );
}

export default function PlayTurnStatus({ proof = null, lines = [] }) {
    // Changed stays out of the input strip — mood/inventory/location proof above
    // the box invites players to steer the model. Full extractions remain in Logs.
    const remembered = proof && typeof proof === 'object'
        ? (proof.remembered || [])
        : (lines || []).filter((l) => l && String(l).trim());
    const visible = { changed: [], remembered };
    if (!proofHasContent(visible)) return null;
    return (
        <div className="play-turn-status" role="status" aria-live="polite">
            <ProofGroup label="Recalled" lines={remembered} />
        </div>
    );
}
