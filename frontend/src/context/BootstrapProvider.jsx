import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from 'react';
import { API_BASE } from '../utils/apiBase';
import { settleWithTimeout } from '../utils/bootSplash';

const BootstrapContext = createContext(null);

export function BootstrapProvider({ children }) {
    const [health, setHealth] = useState(null);
    const [serverUnreachable, setServerUnreachable] = useState(false);
    const [bootstrapDone, setBootstrapDone] = useState(false);
    const [apiStatus, setApiStatus] = useState({ groq: 'ACTIVE', reset_time: '' });
    const initialHealthDoneRef = useRef(false);

    const loadHealth = useCallback(async () => {
        const isInitial = !initialHealthDoneRef.current;
        if (isInitial) {
            setBootstrapDone(false);
        }
        const pingWithRetry = async (tries = 3) => {
            for (let i = 0; i < tries; i += 1) {
                try {
                    const ping = await settleWithTimeout(
                        fetch(`${API_BASE}/api/ping`, { signal: AbortSignal.timeout(4000) }),
                        4000,
                        'ping timeout',
                    );
                    if (ping.ok) return true;
                } catch {
                    /* retry */
                }
                if (i < tries - 1) {
                    await new Promise((resolve) => setTimeout(resolve, 500));
                }
            }
            return false;
        };
        try {
            if (!(await pingWithRetry())) throw new Error('ping failed');
            setServerUnreachable(false);
            // Unlock the shell as soon as the API is alive. Key/Ollama readiness
            // can finish in the background without holding a blank boot screen.
            if (isInitial) {
                initialHealthDoneRef.current = true;
                setBootstrapDone(true);
            }
            try {
                const r = await settleWithTimeout(
                    fetch(`${API_BASE}/api/health`, { signal: AbortSignal.timeout(12000) }),
                    12000,
                    'health timeout',
                );
                if (r.ok) {
                    setHealth(await r.json());
                }
            } catch {
                /* ping already proved the process is up */
            }
        } catch {
            setServerUnreachable(true);
            if (isInitial) {
                setHealth(null);
            }
        } finally {
            initialHealthDoneRef.current = true;
            setBootstrapDone(true);
        }
    }, []);

    useEffect(() => {
        loadHealth();
    }, [loadHealth]);

    const value = useMemo(() => ({
        health,
        setHealth,
        serverUnreachable,
        bootstrapDone,
        apiStatus,
        setApiStatus,
        loadHealth,
    }), [health, serverUnreachable, bootstrapDone, apiStatus, loadHealth]);

    return (
        <BootstrapContext.Provider value={value}>
            {children}
        </BootstrapContext.Provider>
    );
}

export function useBootstrap() {
    const ctx = useContext(BootstrapContext);
    if (!ctx) throw new Error('useBootstrap must be used within BootstrapProvider');
    return ctx;
}
