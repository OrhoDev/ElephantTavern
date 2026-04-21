import requests

r = requests.post('http://127.0.0.1:8000/api/system/memory-dementia-test', json={
    'fact_text': 'The protagonist works during the weekend.',
    'query_text': 'When does the protagonist work?',
    'noise_turns': 50
})
d = r.json()

# Check the debug info
print("DEBUG:", d.get('debug'))
print()
print("EPISODIC HITS:", d['debug'].get('episodic_hits'))
print("SEMANTIC HITS:", d['debug'].get('semantic_hits'))
print()
print("FULL CONTEXT BLOCK:")
print(d['context_block'])
print()
print("LLM ANSWER:", d.get('llm_answer', 'MISSING'))
