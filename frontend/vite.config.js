import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

const __dirname = path.dirname(fileURLToPath(import.meta.url))

function stLibFallback() {
  return {
    name: 'et-st-lib-fallback',
    configureServer(server) {
      server.middlewares.use((req, res, next) => {
        const urlPath = decodeURIComponent(String(req.url || '').split('?')[0] || '')
        if (!urlPath.startsWith('/lib/')) {
          next()
          return
        }
        const rel = urlPath.slice('/lib/'.length)
        const candidate = path.resolve(path.join(__dirname, 'public', 'lib', rel))
        const libRoot = path.resolve(path.join(__dirname, 'public', 'lib'))
        if (!candidate.startsWith(libRoot)) {
          next()
          return
        }
        if (fs.existsSync(candidate) && fs.statSync(candidate).isFile()) {
          next()
          return
        }
        if (rel.endsWith('.js') || rel.endsWith('.mjs')) {
          res.statusCode = 200
          res.setHeader('Content-Type', 'text/javascript; charset=utf-8')
          res.end('export default {};\n')
          return
        }
        if (rel.endsWith('.css')) {
          res.statusCode = 200
          res.setHeader('Content-Type', 'text/css; charset=utf-8')
          res.end('/* et-st lib fallback */\n')
          return
        }
        next()
      })
    },
  }
}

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
  plugins: [react(), localhostOnlyApi(), stLibFallback()],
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
        timeout: 180000,
        proxyTimeout: 180000,
      },
      // Extension folders are served by the API. The trailing slash keeps
      // /scripts/extensions.js (the facade file in public/) on Vite.
      '/scripts/extensions/': {
        target: 'http://127.0.0.1:8000',
        changeOrigin: true,
        xfwd: true,
      },
    },
  },
})
