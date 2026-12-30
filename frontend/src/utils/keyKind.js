/** Which service a pasted key belongs to. Only prefixes that no other service uses. */

export const KEY_SERVICES = [
    { key: 'OPENROUTER_API_KEY', provider: 'openrouter', label: 'OpenRouter', starts: ['sk-or-'] },
    { key: 'ANTHROPIC_API_KEY', provider: 'anthropic', label: 'Anthropic', starts: ['sk-ant-'] },
    { key: 'OPENAI_API_KEY', provider: 'openai', label: 'OpenAI', starts: ['sk-proj-', 'sk-svcacct-', 'sk-admin-'] },
    { key: 'GEMINI_API_KEY', provider: 'gemini', label: 'Google AI Studio', starts: ['AIza'] },
    { key: 'GROQ_API_KEY', provider: 'groq', label: 'Groq', starts: ['gsk_'] },
    { key: 'CEREBRAS_API_KEY', provider: 'cerebras', label: 'Cerebras', starts: ['csk-'] },
    { key: 'GITHUB_MODELS_TOKEN', provider: 'github_models', label: 'GitHub Models', starts: ['github_pat_', 'ghp_'] },
    { key: 'DEEPSEEK_API_KEY', provider: 'deepseek', label: 'DeepSeek', starts: [] },
    { key: 'QWEN_API_KEY', provider: 'qwen', label: 'Qwen', starts: [] },
    { key: 'MISTRAL_API_KEY', provider: 'mistral', label: 'Mistral', starts: [] },
    { key: 'SAMBANOVA_API_KEY', provider: 'sambanova', label: 'SambaNova', starts: [] },
    { key: 'COHERE_API_KEY', provider: 'cohere', label: 'Cohere', starts: [] },
];

/** The provider id, or '' when the key could belong to several services. */
export function keyKind(value) {
    const text = String(value || '').trim();
    return KEY_SERVICES.find((row) => row.starts.some((s) => text.startsWith(s)))?.provider || '';
}
