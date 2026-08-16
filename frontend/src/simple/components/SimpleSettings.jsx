import React, { useState } from 'react';

export default function SimpleSettings({ settings, onSaveSettings, onToggleMode }) {
    const [openRouterKey, setOpenRouterKey] = useState(settings.apiKeys?.openrouter || '');
    const [anthropicKey, setAnthropicKey] = useState(settings.apiKeys?.anthropic || '');
    const [openaiKey, setOpenaiKey] = useState(settings.apiKeys?.openai || '');
    const [provider, setProvider] = useState(settings.provider || 'openrouter');
    const [model, setModel] = useState(settings.model || 'meta-llama/llama-3-8b-instruct:free');

    const handleSave = () => {
        onSaveSettings({
            provider,
            model,
            apiKeys: {
                openrouter: openRouterKey,
                anthropic: anthropicKey,
                openai: openaiKey
            }
        });
    };

    return (
        <div className="sm-settings">
            <div className="sm-settings__header">
                <h2 className="sm-settings__title">Settings</h2>
                <button 
                    onClick={onToggleMode}
                    className="sm-btn sm-btn--ghost"
                    style={{ background: '#065f46', color: '#a7f3d0' }}
                >
                    Switch to Full Mode
                </button>
            </div>

            {/* Provider Config */}
            <div className="sm-settings__section">
                <div className="sm-settings__section-title">API Provider Configuration</div>
                <p className="sm-settings__section-desc">
                    Browser-only emergency mode. API keys live in this device&apos;s IndexedDB
                    and are sent from the page to the provider. Any script, extension, or person
                    with access to this browser can read them. Prefer full-engine play on the
                    same Wi-Fi: keep the PC server running and open that address here so keys
                    stay on the computer.
                </p>

                <div className="sm-field">
                    <label className="sm-field__label">Active Provider</label>
                    <select 
                        value={provider} 
                        onChange={(e) => setProvider(e.target.value)}
                        className="sm-field__select"
                    >
                        <option value="openrouter">OpenRouter</option>
                        <option value="anthropic">Anthropic (Claude)</option>
                        <option value="openai">OpenAI</option>
                    </select>
                </div>
                
                <div className="sm-field">
                    <label className="sm-field__label">Model Name</label>
                    <input 
                        type="text" 
                        value={model} 
                        onChange={(e) => setModel(e.target.value)}
                        placeholder="e.g. meta-llama/llama-3-8b-instruct:free"
                        className="sm-field__input"
                    />
                </div>
            </div>

            {/* API Keys */}
            <div className="sm-settings__section">
                <div className="sm-settings__section-title">API Keys</div>
                <div className="sm-field">
                    <label className="sm-field__label">OpenRouter Key</label>
                    <input 
                        type="password" 
                        value={openRouterKey} 
                        onChange={(e) => setOpenRouterKey(e.target.value)}
                        placeholder="sk-or-v1-..."
                        className="sm-field__input"
                    />
                </div>
                <div className="sm-field">
                    <label className="sm-field__label">Anthropic Key</label>
                    <input 
                        type="password" 
                        value={anthropicKey} 
                        onChange={(e) => setAnthropicKey(e.target.value)}
                        placeholder="sk-ant-..."
                        className="sm-field__input"
                    />
                </div>
                <div className="sm-field">
                    <label className="sm-field__label">OpenAI Key</label>
                    <input 
                        type="password" 
                        value={openaiKey} 
                        onChange={(e) => setOpenaiKey(e.target.value)}
                        placeholder="sk-..."
                        className="sm-field__input"
                    />
                </div>

                <div style={{ paddingTop: '0.75rem', borderTop: '1px solid var(--sm-border-dim)' }}>
                    <button 
                        onClick={handleSave}
                        className="sm-btn sm-btn--primary sm-btn--full"
                    >
                        Save Configuration
                    </button>
                </div>
            </div>
            
            <div className="sm-settings__footer">
                ElephantTavern browser-only mode<br/>
                Reduced path · keys stored in this browser · not full-engine play
            </div>
        </div>
    );
}
