/**
 * API origin for fetch() and asset URLs.
 *
 * Dev (Vite): leave VITE_API_BASE unset — requests use `/api/...` and the dev
 * server proxies to uvicorn (no CORS).
 *
 * Production or split hosts: set VITE_API_BASE e.g. http://127.0.0.1:8000
 */
export const API_BASE = String(import.meta.env.VITE_API_BASE || '').replace(/\/$/, '');
