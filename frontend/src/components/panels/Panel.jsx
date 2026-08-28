import GroundedText from '../GroundedText';

export default function Panel({ data, characters = [] }) {
    if (data.type === 'announcement') return <div className="p-ann apo"><div className="ann-rule" /><h2>{data.text}</h2><div className="ann-rule" /></div>;
    if (data.type === 'impact') return <div className="p-imp ash"><div className="speedlines" /><span>{data.text}</span></div>;
    if (data.type === 'exclamation') return <div className="p-excl apo"><span>{data.text}</span></div>;
    if (data.type === 'status') return <div className="p-sta"><p>{data.text}</p></div>;
    if (data.type === 'world_update') return <div className="p-wu"><p>STATE: {data.text}</p></div>;
    if (data.type === 'sys_event') {
        const help = String(data.text || '').startsWith('Commands:');
        return (
            <div className={`p-sys${help ? ' p-sys--help' : ''}`}>
                <p>{data.text}</p>
            </div>
        );
    }
    if (data.type === 'thought')
        return (
            <div className="p-tho asl">
                <span className="tl">Thought</span>
                <p>
                    &lsquo;
                    <GroundedText text={data.text} characters={characters} as="span" />
                    &rsquo;
                </p>
            </div>
        );
    return (
        <div className="p-exp asl">
            <p>
                <GroundedText text={data.text} characters={characters} as="span" />
            </p>
        </div>
    );
}
