export default function Panel({ data }) {
    if (data.type === 'announcement') return <div className="p-ann apo"><div className="ann-rule" /><h2>{data.text}</h2><div className="ann-rule" /></div>;
    if (data.type === 'impact') return <div className="p-imp ash"><div className="speedlines" /><span>{data.text}</span></div>;
    if (data.type === 'exclamation') return <div className="p-excl apo"><span>{data.text}</span></div>;
    if (data.type === 'status') return <div className="p-sta"><p>— {data.text} —</p></div>;
    if (data.type === 'world_update') return <div className="p-wu"><p>STATE: {data.text}</p></div>;
    if (data.type === 'sys_event') return <div className="p-sys"><p>{data.text}</p></div>;
    if (data.type === 'thought') return <div className="p-tho asl"><span className="tl">Thought</span><p>'{data.text}'</p></div>;
    return <div className="p-exp asl"><p>{data.text}</p></div>;
}
