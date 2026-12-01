// Copies the extra files PDF.js needs at runtime (character maps, fallback
// fonts, image decoders, colour profiles) from node_modules into public/pdfjs
// so Vite serves them in dev and includes them in the build.
// Runs automatically before "npm run dev" and "npm run build".
import { cpSync, existsSync, mkdirSync, readFileSync, rmSync, writeFileSync } from 'node:fs'
import { createRequire } from 'node:module'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const require = createRequire(import.meta.url)
const frontendDir = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..')
const pkgJsonPath = require.resolve('pdfjs-dist/package.json')
const pkgDir = path.dirname(pkgJsonPath)
const { version } = JSON.parse(readFileSync(pkgJsonPath, 'utf8'))

const targetDir = path.join(frontendDir, 'public', 'pdfjs')
const stampFile = path.join(targetDir, '.version')

if (existsSync(stampFile) && readFileSync(stampFile, 'utf8') === version) {
  process.exit(0)
}

rmSync(targetDir, { recursive: true, force: true })
mkdirSync(targetDir, { recursive: true })
for (const dir of ['cmaps', 'standard_fonts', 'wasm', 'iccs']) {
  const source = path.join(pkgDir, dir)
  if (existsSync(source)) cpSync(source, path.join(targetDir, dir), { recursive: true })
}
writeFileSync(stampFile, version)
console.log(`Copied PDF.js ${version} runtime assets to public/pdfjs`)
