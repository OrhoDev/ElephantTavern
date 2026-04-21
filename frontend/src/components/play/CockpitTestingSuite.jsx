import { useState } from 'react';
import PrimaryButton from '../ui/PrimaryButton';
export default function CockpitTestingSuite({ apiBase }) {
    const [factText, setFactText] = useState('The protagonist is allergic to dairy products.');
    const [queryText, setQueryText] = useState('Will he get sick if he eats cheese or drinks milk?');
    const [noiseTurns, setNoiseTurns] = useState(50);
    const [stressReport, setStressReport] = useState(null);
    const [stressLoading, setStressLoading] = useState(false);
    const [stressError, setStressError] = useState('');

    const runStressTest = async () => {
        setStressLoading(true);
        setStressError('');
        setStressReport(null);
        try {
            const res = await fetch(`${apiBase || 'http://127.0.0.1:8000'}/api/system/memory-dementia-test`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({
                    fact_text: factText,
                    query_text: queryText,
                    noise_turns: Number(noiseTurns)
                })
            });
            if (!res.ok) throw new Error(`HTTP error! status: ${res.status}`);
            const data = await res.json();
            setStressReport(data);
        } catch (err) {
            setStressError(err.toString());
        } finally {
            setStressLoading(false);
        }
    };
    return (
        <div className="adv-section">
            <div className="adv-block">
                <h3 className="adv-h3">Memory Stress Test</h3>
                <p className="adv-muted">
                    Inject a target secret into the SQLite memory store, simulate N turns of conversational noise to clear the explicit context window, and then query the engine to verify RAG recall capabilities.
                </p>

                <div className="adv-form-grid" style={{ marginTop: '1rem' }}>
                    <label className="adv-label">
                        Target Secret (Fact)
                        <textarea 
                            className="adv-textarea" 
                            rows={2} 
                            value={factText} 
                            onChange={(e) => setFactText(e.target.value)} 
                            style={{ resize: 'vertical' }}
                        />
                    </label>
                    <label className="adv-label">
                        Recall Query
                        <textarea 
                            className="adv-textarea" 
                            rows={2} 
                            value={queryText} 
                            onChange={(e) => setQueryText(e.target.value)} 
                            style={{ resize: 'vertical' }}
                        />
                    </label>
                    <label className="adv-label">
                        Noise Turns
                        <input 
                            type="number" 
                            className="adv-input" 
                            value={noiseTurns} 
                            value={noiseTurns} 
                            onChange={(e) => setNoiseTurns(e.target.value)} 
                            min={0} 
                            max={500}
                            step={1}
                        />
                    </label>
                </div>

                <div style={{ marginTop: '1rem', marginBottom: '1.5rem' }}>
                    <PrimaryButton onClick={runStressTest} disabled={stressLoading}>
                        {stressLoading ? 'Computing Vectors...' : 'Run Memory Benchmark'}
                    </PrimaryButton>
                </div>

                {stressError && <p className="adv-error">{stressError}</p>}

                {stressReport && (
                    <div style={{ marginTop: '1rem', padding: '1rem', border: '1px solid var(--bd-dim)', borderRadius: 'var(--radius-md)' }}>
                        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '1rem' }}>
                            <span style={{ fontWeight: 'bold' }}>Conclusion: </span>
                            {stressReport.success ? (
                                <span className="adv-ok" style={{ color: 'var(--ac-green)', fontWeight: 'bold' }}>[ STABLE ]</span>
                            ) : (
                                <span className="adv-error" style={{ color: 'var(--ac-red)', fontWeight: 'bold' }}>[ LOST ]</span>
                            )}
                        </div>
                        
                        <div className="adv-diag-grid">
                            <div className="adv-diag-cell">
                                <span className="adv-dk">Benchmark Latency</span>
                                <span className="adv-dv">{stressReport.latency_ms}ms</span>
                            </div>
                            <div className="adv-diag-cell">
                                <span className="adv-dk">Retrieval Latency</span>
                                <span className="adv-dv">{stressReport.retrieval_latency_ms}ms</span>
                            </div>
                        </div>

                        {stressReport.top_matches?.length > 0 && (
                            <div style={{ marginTop: '1rem' }}>
                                <h4 style={{ fontSize: '0.85rem', color: 'var(--tx-muted)', marginBottom: '0.5rem' }}>Top Semantic Matches</h4>
                                <ul style={{ listStyleType: 'none', padding: 0, margin: 0, display: 'flex', flexDirection: 'column', gap: '0.25rem' }}>
                                    {stressReport.top_matches.map((match, i) => (
                                        <li key={i} style={{ fontSize: '0.85rem', display: 'flex', gap: '0.5rem' }}>
                                            <span style={{ color: 'var(--ac-cyan)', minWidth: '3.5rem' }}>[{match.score.toFixed(4)}]</span>
                                            <span style={{ color: 'var(--tx-muted)' }}>Turn {match.turn}:</span>
                                            <span>{match.text}</span>
                                        </li>
                                    ))}
                                </ul>
                            </div>
                        )}

                        {stressReport.extracted_relationships?.length > 0 && (
                            <div style={{ marginTop: '1rem' }}>
                                <h4 style={{ fontSize: '0.85rem', color: 'var(--tx-muted)', marginBottom: '0.5rem' }}>Extracted Truths (Entity Relations)</h4>
                                <ul style={{ listStyleType: 'none', padding: 0, margin: 0, display: 'flex', flexDirection: 'column', gap: '0.25rem' }}>
                                    {stressReport.extracted_relationships.map((rel, i) => (
                                        <li key={i} style={{ fontSize: '0.85rem', display: 'flex', gap: '0.5rem' }}>
                                            <span style={{ color: 'var(--ac-purple)' }}>[TRIPLE]</span>
                                            <span><span style={{color: 'var(--ac-cyan)'}}>{rel.subject}</span> {rel.predicate} <span style={{color: 'var(--ac-green)'}}>{rel.object}</span></span>
                                        </li>
                                    ))}
                                </ul>
                            </div>
                        )}

                        {(stressReport.first_turn || stressReport.last_turn) && (
                            <div style={{ marginTop: '1rem', display: 'flex', flexDirection: 'column', gap: '0.5rem' }}>
                                <h4 style={{ fontSize: '0.85rem', color: 'var(--tx-muted)', marginBottom: '0' }}>Simulated Context Buffer</h4>
                                {stressReport.first_turn && (
                                    <div style={{ fontSize: '0.85rem' }}>
                                        <span style={{ color: 'var(--tx-muted)' }}>[Turn {stressReport.fact_turn_index || 1}] Initial Injection: </span>
                                        <span>"{stressReport.first_turn}"</span>
                                    </div>
                                )}
                                {stressReport.last_turn && stressReport.noise_turns > 0 && (
                                    <>
                                        <div style={{ fontSize: '0.85rem', color: 'var(--tx-muted)', paddingLeft: '2rem' }}>... {stressReport.noise_turns - 1} turns of noise ...</div>
                                        <div style={{ fontSize: '0.85rem' }}>
                                            <span style={{ color: 'var(--tx-muted)' }}>[Turn {stressReport.noise_turns + 1}] Final Noise: </span>
                                            <span>"{stressReport.last_turn}"</span>
                                        </div>
                                    </>
                                )}
                            </div>
                        )}

                        <div style={{ marginTop: '1rem' }}>
                            <h4 style={{ fontSize: '0.85rem', color: 'var(--ac-green)', marginBottom: '0.5rem' }}>Final Payload Passed to LLM (Retrieved Memories)</h4>
                            
                            {stressReport.success && stressReport.noise_turns > 0 && (
                                <p style={{ fontSize: '0.8rem', color: 'var(--tx-muted)', marginBottom: '0.5rem' }}>
                                    <strong style={{ color: 'var(--ac-cyan)' }}>Notice:</strong> The {stressReport.noise_turns} turns of noise are deliberately missing below! The Vector Database successfully filtered out the irrelevant noise and retrieved ONLY your targeted secret from the haystack.
                                </p>
                            )}

                            <pre className="adv-pre" style={{ whiteSpace: 'pre-wrap', maxHeight: '200px', overflowY: 'auto', border: '1px solid var(--ac-green)' }}>
                                {stressReport.context_block || '(EMPTY)'}
                            </pre>
                        </div>
                        
                        {stressReport.llm_answer && (
                            <div style={{ marginTop: '2rem', padding: '1rem', border: '1px solid var(--ac-purple)', borderRadius: 'var(--radius-md)', background: 'rgba(120, 50, 200, 0.05)' }}>
                                <h4 style={{ fontSize: '1rem', color: 'var(--ac-purple)', marginBottom: '0.5rem', textTransform: 'uppercase', letterSpacing: '0.05em' }}>LLM Final Answer</h4>
                                <p style={{ fontSize: '0.9rem', color: 'var(--tx-main)', margin: 0, lineHeight: 1.5 }}>
                                    {stressReport.llm_answer}
                                </p>
                            </div>
                        )}
                    </div>
                )}
            </div>
        </div>
    );
}
