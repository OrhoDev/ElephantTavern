import { createParser } from 'eventsource-parser';

/**
 * apiClient.js
 * 
 * Handles direct browser fetch calls to cloud LLM providers.
 * Injects necessary CORS bypass headers and parses Server-Sent Events (SSE).
 */

export async function streamCloudAPI({
    provider,
    apiKey,
    model,
    messages,
    temperature = 0.8,
    max_tokens = 500,
    onToken,
    onError
}) {
    let url = '';
    const headers = {
        'Content-Type': 'application/json',
        'Authorization': `Bearer ${apiKey}`
    };

    if (provider === 'openrouter') {
        url = 'https://openrouter.ai/api/v1/chat/completions';
        headers['HTTP-Referer'] = window.location.origin;
        headers['X-Title'] = 'ElephantTavern Simple Mode';
    } else if (provider === 'openai') {
        url = 'https://api.openai.com/v1/chat/completions';
        // OpenAI sdk handles dangerouslyAllowBrowser, but since we are doing direct fetch:
        // Direct fetch to OpenAI usually works fine from browsers if it's localhost, 
        // but for hosted PWA we might need a proxy or we just try direct fetch.
        // There is no explicit header for OpenAI fetch, the restriction is in their JS SDK.
    } else if (provider === 'anthropic') {
        url = 'https://api.anthropic.com/v1/messages';
        headers['x-api-key'] = apiKey;
        delete headers['Authorization'];
        headers['anthropic-version'] = '2023-06-01';
        headers['anthropic-dangerous-direct-browser-access'] = 'true'; // CRITICAL for browser CORS
    } else {
        throw new Error(`Unsupported provider: ${provider}`);
    }

    const body = {
        model,
        messages,
        temperature,
        max_tokens,
        stream: true
    };

    // Anthropic uses max_tokens instead of max_tokens in some endpoints, but let's conform to their schema
    if (provider === 'anthropic') {
        body.system = messages.filter(m => m.role === 'system').map(m => m.content).join('\n');
        body.messages = messages.filter(m => m.role !== 'system');
    }

    try {
        const response = await fetch(url, {
            method: 'POST',
            headers,
            body: JSON.stringify(body)
        });

        if (!response.ok) {
            const errText = await response.text();
            throw new Error(`API Error ${response.status}: ${errText}`);
        }

        const reader = response.body.getReader();
        const decoder = new TextDecoder('utf-8');
        let done = false;

        const parser = createParser((event) => {
            if (event.type === 'event') {
                if (event.data === '[DONE]') return;
                try {
                    const data = JSON.parse(event.data);
                    let token = '';
                    
                    if (provider === 'anthropic') {
                        if (data.type === 'content_block_delta' && data.delta.text) {
                            token = data.delta.text;
                        }
                    } else {
                        // OpenAI / OpenRouter format
                        token = data.choices[0]?.delta?.content || '';
                    }

                    if (token) {
                        onToken(token);
                    }
                } catch (e) {
                    console.warn("SSE parse error", e, event.data);
                }
            }
        });

        while (!done) {
            const { value, done: readerDone } = await reader.read();
            done = readerDone;
            if (value) {
                const chunk = decoder.decode(value, { stream: true });
                parser.feed(chunk);
            }
        }
    } catch (err) {
        if (onError) onError(err);
        else throw err;
    }
}
