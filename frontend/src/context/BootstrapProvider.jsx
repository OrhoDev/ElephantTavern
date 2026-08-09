import { createContext, useCallback, useContext, useEffect, useRef, useState } from 'react';
import { API_BASE } from '../utils/apiBase';

const BootstrapContext = createContext(null);

export function BootstrapProvider({ children }) {
    const [health, setHealth] = useState(null);
    const [serverUnreachable, setServerUnreachable] = useState(false);
    const [bootstrapDone, setBootstrapDone] = useState(false);
    const [apiStatus, setApiStatus] = useState({ groq: 'ACTIVE', reset_time: '' });
    const initialHealthDoneRef = useRef(false);

    const loadHealth = useCallback(async () => {
        if (!initialHealthDoneRef.current) {
            setBootstrapDone(false);
        }
        const pingWithRetry = async (tries = 3) => {
            for (let i = 0; i < tries; i += 1) {
                try {
                    const ping = await fetch(`${API_BASE}/api/ping`, { signal: AbortSignal.timeout(4000) });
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
            const r = await fetch(`${API_BASE}/api/health`, { signal: AbortSignal.timeout(12000) });
            if (!r.ok) throw new Error('bad status');
            setHealth(await r.json());
            setServerUnreachable(false);
        } catch {
            setServerUnreachable(true);
            if (!initialHealthDoneRef.current) {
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

    const value = {
        health,
        setHealth,
        serverUnreachable,
        bootstrapDone,
        apiStatus,
        setApiStatus,
        loadHealth,
    };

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
