/** Target ──( Role )──► Stance — one compact directed edge from the focal character's POV. */
function EdgeLine({ target, role = '', stance = '', className = '' }) {
    const readable = role
        ? `${target}, role ${role}, stance ${stance}`
        : `${target}, stance ${stance}`;

    return (
        <div className={`wing-rel-edge__main ${className}`.trim()}>
            <span className="et-sr-only">{readable}</span>
            <span className="wing-rel-target" aria-hidden>
                {target}
            </span>
            <span className="wing-rel-bridge" aria-hidden>
                {role ? (
                    <>
                        <span className="wing-rel-dash">──(</span>
                        <span className="wing-rel-role">{role}</span>
                        <span className="wing-rel-dash">)──►</span>
                    </>
                ) : (
                    <span className="wing-rel-dash">──►</span>
                )}
            </span>
            <span className="wing-rel-stance" aria-hidden>
                {stance}
            </span>
        </div>
    );
}

export default function RelationshipEdgeRow({
    target,
    role = '',
    stance = '',
    dense = false,
    reciprocal = null,
}) {
    return (
        <div className={`wing-rel-edge${dense ? ' wing-rel-edge--dense' : ''}`}>
            <EdgeLine target={target} role={role} stance={stance} />
            {reciprocal ? (
                <div className="wing-rel-reciprocal">
                    <span className="wing-rel-reciprocal-label">{reciprocal.from}&apos;s view</span>
                    <EdgeLine
                        target={reciprocal.target || target}
                        role={reciprocal.role}
                        stance={reciprocal.stance}
                        className="wing-rel-edge__main--reciprocal"
                    />
                </div>
            ) : null}
        </div>
    );
}
