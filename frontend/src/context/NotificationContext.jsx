import React, { createContext, useContext, useState, useCallback, useMemo } from 'react';
import GhostButton from '../components/ui/GhostButton';
import { Icons } from '../components/ui/Icons';

const NotificationContext = createContext(null);

export function NotificationProvider({ children }) {
    const [toasts, setToasts] = useState([]);
    const [modal, setModal] = useState(null); // { message, title, onConfirm, onCancel, confirmText, cancelText, type }
    const [prompt, setPrompt] = useState(null); // { message, title, onConfirm, onCancel, confirmText, cancelText, defaultValue }
    const [promptValue, setPromptValue] = useState('');

    const notify = useCallback((message, type = 'info', duration = 5000) => {
        const id = Date.now() + Math.random();
        setToasts(prev => [...prev, { id, message, type }]);
        if (duration > 0) {
            setTimeout(() => {
                setToasts(prev => prev.filter(t => t.id !== id));
            }, duration);
        }
    }, []);

    const confirm = useCallback((options) => {
        return new Promise((resolve) => {
            setModal({
                title: options.title || 'Confirm Action',
                message: options.message || 'Are you sure?',
                confirmText: options.confirmText || 'Confirm',
                cancelText: options.cancelText || 'Cancel',
                type: options.type || 'warning',
                onConfirm: () => {
                    setModal(null);
                    resolve(true);
                },
                onCancel: () => {
                    setModal(null);
                    resolve(false);
                }
            });
        });
    }, []);

    const promptUser = useCallback((options) => {
        return new Promise((resolve) => {
            setPromptValue(options.defaultValue || '');
            setPrompt({
                title: options.title || 'Input Required',
                message: options.message || 'Please enter a value:',
                confirmText: options.confirmText || 'Save',
                cancelText: options.cancelText || 'Cancel',
                onConfirm: (val) => {
                    setPrompt(null);
                    resolve(val);
                },
                onCancel: () => {
                    setPrompt(null);
                    resolve(null);
                }
            });
        });
    }, []);

    const removeToast = useCallback((id) => {
        setToasts(prev => prev.filter(t => t.id !== id));
    }, []);

    const value = useMemo(() => ({ notify, confirm, prompt: promptUser }), [notify, confirm, promptUser]);

    return (
        <NotificationContext.Provider value={value}>
            {children}
            
            {/* Toast Container */}
            <div className="et-notification-container">
                {toasts.map(toast => (
                    <div key={toast.id} className={`et-toast et-toast--${toast.type || 'info'}`} role="status">
                        <div className="et-toast__icon" aria-hidden>
                            {toast.type === 'error' && <Icons.AlertCircle />}
                            {toast.type === 'success' && <Icons.CheckCircle />}
                            {toast.type === 'info' && <Icons.Info />}
                            {toast.type === 'warning' && <Icons.AlertTriangle />}
                        </div>
                        <div className="et-toast__message">{toast.message}</div>
                        <GhostButton
                            type="button"
                            className="et-toast__close et-btn--icon et-btn--ghost"
                            onClick={() => removeToast(toast.id)}
                            title="Dismiss"
                            aria-label="Dismiss notification"
                        >
                            <Icons.X className="w-3.5 h-3.5" aria-hidden />
                        </GhostButton>
                    </div>
                ))}
            </div>

            {/* Modal Container */}
            {modal && (
                <div className="et-modal-overlay glass-heavy" onClick={modal.onCancel}>
                    <div className="et-modal glass specular-edge" onClick={e => e.stopPropagation()}>
                        <div className={`et-modal__header et-modal__header--${modal.type}`}>
                            <h3 className="et-modal__title">{modal.title}</h3>
                        </div>
                        <div className="et-modal__body">
                            <p>{modal.message}</p>
                        </div>
                        <div className="et-modal__footer">
                            <button className="et-btn et-btn--ghost" onClick={modal.onCancel}>
                                {modal.cancelText}
                            </button>
                            <button 
                                className={`et-btn ${modal.type === 'danger' ? 'et-btn--danger' : 'et-btn--primary'}`} 
                                onClick={modal.onConfirm}
                            >
                                {modal.confirmText}
                            </button>
                        </div>
                    </div>
                </div>
            )}

            {/* Prompt Container */}
            {prompt && (
                <div className="et-modal-overlay glass-heavy" onClick={prompt.onCancel}>
                    <div className="et-modal glass specular-edge" onClick={e => e.stopPropagation()}>
                        <div className="et-modal__header">
                            <h3 className="et-modal__title">{prompt.title}</h3>
                        </div>
                        <div className="et-modal__body">
                            <p className="mb-2">{prompt.message}</p>
                            <input 
                                type="text"
                                autoFocus
                                className="et-studio-input w-full"
                                value={promptValue}
                                onChange={e => setPromptValue(e.target.value)}
                                onKeyDown={e => {
                                    if (e.key === 'Enter') prompt.onConfirm(promptValue);
                                    if (e.key === 'Escape') prompt.onCancel();
                                }}
                            />
                        </div>
                        <div className="et-modal__footer">
                            <button className="et-btn et-btn--ghost" onClick={prompt.onCancel}>
                                {prompt.cancelText}
                            </button>
                            <button 
                                className="et-btn et-btn--primary" 
                                onClick={() => prompt.onConfirm(promptValue)}
                            >
                                {prompt.confirmText}
                            </button>
                        </div>
                    </div>
                </div>
            )}
        </NotificationContext.Provider>
    );
}

export function useNotifications() {
    const context = useContext(NotificationContext);
    if (!context) throw new Error('useNotifications must be used within a NotificationProvider');
    return context;
}
