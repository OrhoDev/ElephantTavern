/** User-facing + technical copy for Models & Cost settings. */

export const PROVIDER_OPTIONS = [
    { value: 'cerebras', label: 'Cerebras', hint: 'Fast · high daily volume' },
    { value: 'groq', label: 'Groq', hint: 'Very fast · watch TPM on long turns' },
    { value: 'sambanova', label: 'SambaNova', hint: 'Free tier · no card on file' },
    { value: 'openrouter', label: 'OpenRouter', hint: 'Broad models · :free slugs rotate' },
    { value: 'mistral', label: 'Mistral', hint: 'Experiment plan · ~2 RPM overflow' },
    { value: 'github_models', label: 'GitHub Models', hint: 'Occasional quality pass' },
    { value: 'cohere', label: 'Cohere', hint: 'Last resort · 1k calls/mo trial' },
    { value: 'gemini', label: 'Google AI Studio', hint: 'Gemini · fast Flash models' },
    { value: 'ollama', label: 'Ollama (local)', hint: 'Free · runs on your PC' },
    { value: 'anthropic', label: 'Anthropic', hint: 'Claude · strong prose' },
    { value: 'openai', label: 'OpenAI', hint: 'GPT · reliable API' },
];

export function providerOptions() {
    return PROVIDER_OPTIONS;
}

export const TASK_GUIDE = {
    narrator: {
        label: 'Narrator',
        user:
            'Writes the story you see — scene description, NPC dialogue, and action outcomes.',
        technical:
            'Largest prompt each turn (world state, history, NPC intents). Outputs <narration> only. Temperature ~0.35–0.8.',
        when: 'Every turn (unless blocked by the referee).',
    },
    intent: {
        label: 'Intent (NPC)',
        user:
            'Plans what each NPC will try to do before the narrator writes the scene.',
        technical:
            'JSON per NPC: action, beat, target. Fed into the narrator as resolved_npc_actions.',
        when: 'Most turns with NPCs present; skipped in some social modes.',
    },
    referee: {
        label: 'Referee',
        user:
            'Checks whether your action violates hard rules or impossible world mechanics.',
        technical:
            'Pre-narration VALID / INVALID verdict. Temperature 0. Skipped on pure dialogue when no rules apply.',
        when: 'When rules validation is on and the action might break constraints.',
    },
    classifier: {
        label: 'Classifier (Analyst validation)',
        user:
            'Validates analyst extractions — checks whether HP, inventory, and relationship changes match the narration.',
        technical:
            'Bulk validator inside the analyst pipeline (post-extraction). Uses the classifier model slot, not a separate pre-pass.',
        when: 'When the analyst extracts state changes that need validation.',
    },
    analyst: {
        label: 'Analyst',
        user:
            'Updates simulation state after narration — HP, conditions, moods, and memory facts.',
        technical:
            'Post-narration JSON extraction (vitals_delta, attributes, relations). Applies changes to the live roster.',
        when: 'After narration when memory/analyst systems are enabled.',
    },
    summarizer: {
        label: 'Summarizer',
        user:
            'Compresses long play history into chronicle notes and relationship memos.',
        technical:
            'Session summaries and memo refresh; not on every turn.',
        when: 'Background / session maintenance.',
    },
    architect: {
        label: 'Generate with AI',
        user:
            'Studio helper — turns pasted character or world text into structured fields.',
        technical:
            'Authoring and import flows in Studio; not used during live chat turns.',
        when: 'World/character import in Studio only.',
    },
    embedder: {
        label: 'Embedder',
        user:
            'Powers semantic search over lore and past events (memory retrieval).',
        technical:
            'Vector embeddings via OpenAI, Gemini, or Ollama. Configured under Embeddings above.',
        when: 'When memory / NCE semantic search is active.',
    },
};

/** Short labels for model dropdowns; hints show in the picker list. */
export const MODEL_GUIDE = {
    'llama3.2:3b': {
        user: 'Tiny local · fastest',
        technical: 'Ollama. Good for classifier/referee on modest hardware.',
    },
    'llama3.1:8b': {
        user: 'Balanced local model',
        technical: 'Ollama. Reasonable intent/narrator fallback if VRAM allows.',
    },
    'nomic-embed-text': {
        user: 'Local embeddings',
        technical: 'Ollama embedding model for semantic memory.',
    },
    'llama-3.1-8b-instant': {
        user: 'Very fast & cheap',
        technical: 'Groq hosted Llama 3.1 8B. Ideal for referee, classifier, intent.',
    },
    'llama-3.3-70b-versatile': {
        user: 'Stronger Groq model',
        technical: 'Groq Llama 3.3 70B. Better JSON/reasoning for analyst.',
    },
    'claude-haiku-4-5-20251001': {
        user: 'Fast Claude · utility',
        technical: 'Anthropic Haiku. Low cost; good fallbacks for structured tasks.',
    },
    'claude-sonnet-4-6': {
        user: 'Top-tier prose',
        technical: 'Anthropic Sonnet. Default-quality narrator; higher cost per turn.',
    },
    'gpt-4o-mini': {
        user: 'Budget OpenAI',
        technical: 'OpenAI mini. Cheap structured output fallback.',
    },
    'gpt-4o': {
        user: 'Capable narrator',
        technical: 'OpenAI GPT-4o. Strong creative fallback for narration.',
    },
    'gemini-3.5-flash': {
        user: 'Fast · great value',
        technical: 'Google Gemini 3.5 Flash. Low latency creative prose.',
    },
    'gemini-3.1-flash-lite': {
        user: 'Cheapest Gemini',
        technical: 'Gemini 3.1 Flash-Lite. Utility / analyst budget option.',
    },
    'gemini-3.1-flash-lite-preview': {
        user: 'Preview Flash-Lite',
        technical: 'Preview tier; same use case as flash-lite.',
    },
    'gemini-3.1-pro-preview': {
        user: 'High-quality reasoning',
        technical: 'Gemini 3.1 Pro preview. Heavier analyst or narrator option.',
    },
    'gemini-3-flash-preview': {
        user: 'Fast narrator · preview',
        technical: 'Gemini 3 Flash preview. Common default for narration.',
    },
    'gemini-3-pro-preview': {
        user: 'Premium prose',
        technical: 'Gemini 3 Pro preview. Slower, richer narration.',
    },
    'gemini-2.5-flash': {
        user: 'Stable fast Gemini',
        technical: 'Gemini 2.5 Flash. Reliable mid-cost creative model.',
    },
    'gemini-2.5-flash-lite': {
        user: 'Light utility',
        technical: 'Gemini 2.5 Flash-Lite. Cheap structured tasks.',
    },
    'gemini-2.5-pro': {
        user: 'Deep reasoning',
        technical: 'Gemini 2.5 Pro. Analyst or narrator when quality matters.',
    },
    'gemini-2.0-flash': {
        user: 'Previous-gen fast',
        technical: 'Gemini 2.0 Flash. Solid analyst fallback.',
    },
    'gemini-2.0-flash-lite': {
        user: 'Previous-gen lite',
        technical: 'Gemini 2.0 Flash-Lite. Minimal cost utility model.',
    },
    'text-embedding-3-small': {
        user: 'OpenAI embeddings',
        technical: 'Default OpenAI embedding model for memory search.',
    },
    'gemini-embedding-001': {
        user: 'Google embeddings',
        technical: 'Gemini embedding model for semantic retrieval.',
    },
    'gpt-oss-120b': {
        user: 'Cerebras fast default',
        technical: 'Verify against live Cerebras model list before production.',
    },
    'Meta-Llama-3.3-70B-Instruct': {
        user: 'SambaNova Llama 3.3',
        technical: 'SambaNova hosted Llama 3.3 70B instruct.',
    },
    'meta-llama/llama-3.3-70b-instruct:free': {
        user: 'OpenRouter free Llama',
        technical: 'Free-tier slug — roster rotates; pick live :free models in dashboard.',
    },
    'meta-llama/llama-3.1-8b-instruct:free': {
        user: 'OpenRouter free 8B',
        technical: 'Utility / classifier lane on OpenRouter free tier.',
    },
    'mistral-small-latest': {
        user: 'Mistral small',
        technical: 'Experiment plan — low RPM; use as overflow/batch lane.',
    },
    'openai/gpt-4o-mini': {
        user: 'GitHub Models mini',
        technical: 'GitHub inference API — not rated for production.',
    },
    'command-a-plus-05-2026': {
        user: 'Cohere Command A+',
        technical: 'Cohere compatibility API — trial key, 1k calls/month.',
    },
};

export function modelOptionHint(modelId) {
    const g = MODEL_GUIDE[String(modelId || '').trim()];
    return g ? g.user : '';
}

export function modelOptionLabel(modelId) {
    const id = String(modelId || '').trim();
    if (!id) return '';
    return id;
}

export function modelOptionTitle(modelId) {
    const g = MODEL_GUIDE[String(modelId || '').trim()];
    return g ? g.technical : 'Enter the exact model id from your provider\'s API.';
}

export function taskGuide(task) {
    return TASK_GUIDE[task] || null;
}
