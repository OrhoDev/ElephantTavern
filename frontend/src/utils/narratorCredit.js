const PROVIDER_LABEL = {
    anthropic: 'Anthropic',
    cerebras: 'Cerebras',
    cohere: 'Cohere',
    deepseek: 'DeepSeek',
    gemini: 'Gemini',
    github_models: 'GitHub Models',
    groq: 'Groq',
    local_openai: 'Local',
    mistral: 'Mistral',
    ollama: 'Ollama',
    openai: 'OpenAI',
    openrouter: 'OpenRouter',
    qwen: 'Qwen',
    sambanova: 'SambaNova',
};

/** One line under a reply: who wrote it. Empty when the turn has no narrator route. */
export function narratorCreditFromTurn(turn) {
    const routes = turn?.diagnostics?.llm_routes;
    if (!Array.isArray(routes)) return '';
    const row = routes.find((item) => String(item?.stage || '').toLowerCase() === 'narrator');
    if (!row) return '';
    const provider = String(row.provider || '').trim().toLowerCase();
    const model = String(row.model || '').trim();
    const label = PROVIDER_LABEL[provider] || (provider ? provider : '');
    if (!label && !model) return '';
    const who = label && model ? `${label} · ${model}` : (label || model);
    return row.fallback_used ? `${who} · backup` : who;
}
