import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

const LOOPBACK = new Set(['127.0.0.1', '::1', '::ffff:127.0.0.1', ':ffff:127.0.0.1'])

function peerIsLoopback(addr) {
  const raw = String(addr || '').trim().toLowerCase()
  if (LOOPBACK.has(raw)) return true
  return raw.startsWith('::ffff:') && LOOPBACK.has(raw.slice(7))
}

function localhostOnlyApi() {
  const prefixes = ['/api/keys', '/api/admin']
  return {
    name: 'et-localhost-only-api',
    configureServer(server) {
      server.middlewares.use((req, res, next) => {
        const path = String(req.url || '').split('?')[0]
        if (!prefixes.some((p) => path === p || path.startsWith(`${p}/`))) {
          next()
          return
        }
        if (peerIsLoopback(req.socket?.remoteAddress)) {
          next()
          return
        }
        res.statusCode = 403
        res.setHeader('Content-Type', 'application/json')
        res.end(JSON.stringify({ detail: 'Localhost only' }))
      })
    },
  }
}

// https://vite.dev/config/
export default defineConfig({
  plugins: [react(), localhostOnlyApi()],
  server: {
    // LAN phones hit Vite; /api is proxied to loopback uvicorn. Do not bind the API to 0.0.0.0.
    host: true,
    proxy: {
      // Boot probes should fail fast. Play turns/regenerates often run 8–30s;
      // an 8s /api timeout aborts the stream, the UI restores the old draft,
      // and a JSON retry 409s on the still-held session lock.
      '/api/ping': {
        target: 'http://127.0.0.1:8000',
        changeOrigin: true,
        xfwd: true,
        timeout: 8000,
        proxyTimeout: 8000,
      },
      // Wiki crawl + batch Architect can run well past a play turn. Vite's
      // default /api window is 3 minutes and surfaces as TypeError: Failed to fetch.
      '/api/studio/analyst': {
        target: 'http://127.0.0.1:8000',
        changeOrigin: true,
        xfwd: true,
        timeout: 1_800_000,
        proxyTimeout: 1_800_000,
      },
      '/api': {
        target: 'http://127.0.0.1:8000',
        changeOrigin: true,
        xfwd: true,
        // As long as the client waits for a silent model (TURN_IDLE_MS).
        timeout: 600000,
        proxyTimeout: 600000,
      },
    },
  },
})
