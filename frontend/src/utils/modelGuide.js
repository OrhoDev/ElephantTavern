/** Labels for Models & Cost settings. */

export const PROVIDER_OPTIONS = [
    { value: 'cerebras', label: 'Cerebras' },
    { value: 'groq', label: 'Groq' },
    { value: 'sambanova', label: 'SambaNova' },
    { value: 'openrouter', label: 'OpenRouter' },
    { value: 'mistral', label: 'Mistral' },
    { value: 'github_models', label: 'GitHub Models' },
    { value: 'cohere', label: 'Cohere' },
    { value: 'deepseek', label: 'DeepSeek' },
    { value: 'qwen', label: 'Qwen' },
    { value: 'gemini', label: 'Google AI Studio' },
    { value: 'ollama', label: 'Ollama (local)' },
    { value: 'anthropic', label: 'Anthropic' },
    { value: 'openai', label: 'OpenAI' },
];

export function providerOptions() {
    return PROVIDER_OPTIONS;
}

export const TASK_GUIDE = {
    narrator: {
        label: 'Narrator',
        user: 'Writes scene, dialogue, and action outcomes.',
        technical:
            'Largest prompt each turn (world state, history, NPC intents). Outputs <narration> only. Temperature ~0.35–0.8. All built-in providers stream progressively.',
        when: 'Every turn (unless blocked by the referee).',
    },
    intent: {
        label: 'Intent (NPC)',
        user: 'Plans NPC actions before narration.',
        technical:
            'JSON per NPC: action, beat, target. Fed into the narrator as resolved_npc_actions.',
        when: 'Most turns with NPCs present; skipped in some social modes.',
    },
    referee: {
        label: 'Referee',
        user: 'Checks actions against hard rules and mechanics.',
        technical:
            'Pre-narration VALID / INVALID verdict. Temperature 0. Skipped on pure dialogue when no rules apply.',
        when: 'When rules validation is on and the action might break constraints.',
    },
    classifier: {
        label: 'Classifier (Analyst validation)',
        user: 'Checks analyst extractions against the narration.',
        technical:
            'Bulk validator inside the analyst pipeline (post-extraction). Uses the classifier model slot, not a separate pre-pass.',
        when: 'When the analyst extracts state changes that need validation.',
    },
    analyst: {
        label: 'Analyst',
        user: 'Updates HP, conditions, and memory after narration.',
        technical:
            'Post-narration JSON extraction (vitals_delta, attributes, relations). Applies changes to the live roster.',
        when: 'After narration when memory/analyst systems are enabled.',
    },
    summarizer: {
        label: 'Summarizer',
        user: 'Compresses long history into notes.',
        technical:
            'Session summaries and memo refresh; not on every turn.',
        when: 'Background / session maintenance.',
    },
    architect: {
        label: 'Generate with AI',
        user: 'Turns pasted text into structured Studio fields.',
        technical:
            'Authoring and import flows in Studio; not used during live chat turns.',
        when: 'World/character import in Studio only.',
    },
    world_event: {
        label: 'Off-screen beats',
        user: 'A cheap model writes one or two sentences about people who are not with you. It is not the story model. A higher temperature is normal, because the lines should vary.',
        technical:
            'Task world_event. Default temperature 1.1, short completion cap. Look → Atmosphere turns it off or sets the gap. The sentence is stored for witnesses, not copied into the player transcript.',
        when: 'Every N player turns in Play, when the switch is on and a pair meets away from the player.',
    },
    style_steering: {
        label: 'Style notes',
        user: 'A small background model turns /good and /bad ratings into a few style notes for the narrator.',
        technical:
            'Task style_steering. Temperature stays low (default 0.2). Look → Presentation can turn it off.',
        when: 'After a few ratings, in the background.',
    },
    embedder: {
        label: 'Embedder',
        user: 'Semantic search over lore and memory.',
        technical:
            'Vector embeddings via OpenAI, Gemini, or Ollama. Configured under Embeddings above.',
        when: 'When memory / NCE semantic search is active.',
    },
};

/** Short labels for model dropdowns; hints show in the picker list. */
export const MODEL_GUIDE = {
    'llama3.2:3b': {
        user: 'Tiny local, fastest',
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
        user: 'Retired Groq model',
        technical: 'Retired Aug 2026. Use openai/gpt-oss-20b instead.',
    },
    'llama-3.3-70b-versatile': {
        user: 'Retired Groq model',
        technical: 'Retired Aug 2026. Narrator defaults use Gemini/Claude; Groq utility uses openai/gpt-oss-20b.',
    },
    'openai/gpt-oss-20b': {
        user: 'Fast Groq utility',
        technical: 'Groq gpt-oss-20b. Utility/fallback only — not a storytelling narrator default.',
    },
    'openai/gpt-oss-120b': {
        user: 'Retired Groq routing default',
        technical: 'Retired for ElephantTavern creative routing (weak prose). Migrates to openai/gpt-oss-20b on Groq utility slots.',
    },
    'qwen/qwen3.6-27b': {
        user: 'Optional Groq model',
        technical: 'Groq-hosted Qwen3.6 27B. Available in the model list; not the narrator default.',
    },
    'claude-haiku-4-5-20251001': {
        user: 'Fast Claude, utility',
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
    'gemini-3.6-flash': {
        user: 'Current Gemini Flash',
        technical: 'Google Gemini 3.6 Flash. Recommended replacement for Gemini 2.0 Flash.',
    },
    'gemini-3.5-flash': {
        user: 'Fast, great value',
        technical: 'Google Gemini 3.5 Flash. Low latency creative prose.',
    },
    'gemini-3.5-flash-lite': {
        user: 'Cheap Gemini lite',
        technical: 'Gemini 3.5 Flash-Lite. Utility / analyst budget option.',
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
        user: 'Fast narrator, preview',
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
        user: 'Retired Gemini model',
        technical: 'Retired June 2026. Use gemini-3.6-flash instead.',
    },
    'gemini-2.0-flash-lite': {
        user: 'Retired Gemini model',
        technical: 'Retired June 2026. Use gemini-3.5-flash-lite instead.',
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
    'openrouter/free': {
        user: 'OpenRouter free router',
        technical: 'Can land on safety/classifier models — prefer a fixed :free chat slug for Story.',
    },
    'google/gemma-4-31b-it:free': {
        user: 'OpenRouter free Gemma 4 31B',
        technical: 'Default Story/creative lane on OpenRouter free tier.',
    },
    'google/gemma-4-26b-a4b-it:free': {
        user: 'OpenRouter free Gemma 4 MoE',
        technical: 'Utility / classifier lane on OpenRouter free tier.',
    },
    'meta-llama/llama-3.3-70b-instruct:free': {
        user: 'OpenRouter free Llama (retired)',
        technical: 'Slug retired by OpenRouter; migrates to openrouter/free.',
    },
    'meta-llama/llama-3.1-8b-instruct:free': {
        user: 'OpenRouter free 8B (retired)',
        technical: 'Slug retired by OpenRouter; migrates to a current free Gemma.',
    },
    'mistral-small-latest': {
        user: 'Mistral small',
        technical: 'Experiment plan. Low RPM; use as overflow/batch lane.',
    },
    'openai/gpt-4o-mini': {
        user: 'GitHub Models mini',
        technical: 'GitHub inference API. Not rated for production.',
    },
    'command-a-plus-05-2026': {
        user: 'Cohere Command A+',
        technical: 'Cohere compatibility API. Trial key, 1k calls/month.',
    },
    'deepseek-flash': {
        user: 'DeepSeek Flash (paid)',
        technical: 'DeepSeek V4.1 Flash. Optional story hop; thinking disabled on narrator by default.',
    },
    'qwen3.7-flash': {
        user: 'Qwen 3.7 Flash (paid)',
        technical: 'Alibaba Model Studio. Optional story hop; thinking disabled by default. Set QWEN_BASE_URL to the same region as the key.',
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
