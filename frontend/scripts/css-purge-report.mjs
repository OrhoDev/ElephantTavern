/**
 * Writes PurgeCSS output to .purgecss-report/ for manual review (does not change src/).
 * Uses programmatic API to avoid PurgeCSS CLI config path bugs on Windows.
 */
import { createRequire } from 'module'
import fs from 'fs'
import path from 'path'
import { fileURLToPath } from 'url'
import { PurgeCSS } from 'purgecss'

const __dirname = path.dirname(fileURLToPath(import.meta.url))
const root = path.join(__dirname, '..')
const require = createRequire(import.meta.url)
const baseConfig = require('../purgecss.config.cjs')

const outDir = path.join(root, '.purgecss-report')
fs.mkdirSync(outDir, { recursive: true })

process.chdir(root)

const results = await new PurgeCSS().purge({
  ...baseConfig,
  output: undefined,
  rejected: true,
  rejectedCss: true,
})

const summary = []

for (const r of results) {
  const base = path.basename(r.file || 'unknown.css')
  const safeName = base.replace(/[^\w.-]/g, '_')
  fs.writeFileSync(path.join(outDir, safeName), r.css, 'utf8')
  const nRej = r.rejected?.length ?? 0
  summary.push({ file: base, rejectedSelectors: nRej })
  if (nRej > 0) {
    fs.writeFileSync(path.join(outDir, `${safeName}.rejected.txt`), r.rejected.join('\n'), 'utf8')
  }
  if (r.rejectedCss && r.rejectedCss.trim()) {
    fs.writeFileSync(path.join(outDir, `${safeName}.rejected.css`), r.rejectedCss, 'utf8')
  }
}

fs.writeFileSync(path.join(outDir, 'SUMMARY.json'), `${JSON.stringify(summary, null, 2)}\n`, 'utf8')

const totalRejected = summary.reduce((a, x) => a + x.rejectedSelectors, 0)
console.log(`PurgeCSS report → ${outDir} (${totalRejected} rejected selector(s) across ${summary.length} file(s))`)
console.log('See SUMMARY.json and *.rejected.* — verify before deleting rules in src/.')
