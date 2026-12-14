// Retain upstream license texts for installed web dependencies, including bundled components.
import { existsSync, mkdirSync, readFileSync, readdirSync, writeFileSync } from 'node:fs'
import { join, resolve, sep } from 'node:path'

const root = process.cwd()
const manifest = dir => JSON.parse(readFileSync(join(dir, 'package.json'), 'utf8'))
const seen = new Set()
const output = []
const indexed = new Set()
const records = []
const vendorNotices = /^(?:licen[cs]es?|copying|copyright|notice|third[-_ ]?party(?:[-_ ]?notices?)?)(?:$|[.-])/i

// Some published packages omit their project's license file. Identify supplemental
// notices separately so a reviewer can trace the actual source of each text.
function supplemental(meta, dir) {
  const { name, version } = meta
  if (name === '@iconify-json/logos' && version === '1.2.21') return 'third-party/logos-cc0.txt'
  if (name === 'react-resizable-panels' && version === '3.0.6') return 'third-party/react-resizable-panels-3.0.6.txt'
  if (['embla-carousel', 'embla-carousel-react', 'embla-carousel-reactive-utils'].includes(name) &&
      version === '8.6.0') return 'third-party/embla-8.6.0.txt'
  if (name === '@ai-sdk/provider-utils') return 'node_modules/@ai-sdk/provider/LICENSE'
  if (name.startsWith('@radix-ui/')) return 'node_modules/@radix-ui/react-dialog/LICENSE'
  if (name.startsWith('@napi-rs/canvas-')) return 'node_modules/@napi-rs/canvas/LICENSE'
  if (name === 'server-only' || name === 'client-only') return 'node_modules/react/LICENSE'
  if (name.startsWith('@img/sharp-libvips-')) return join(dir.slice(root.length + 1), 'README.md')
}

function visit(dir, pkg) {
  const dependencies = { ...pkg.dependencies, ...pkg.optionalDependencies }
  if (dir === root) dependencies['@iconify-json/logos'] = '*'
  for (const name of Object.keys(dependencies).sort()) {
    if (!/^(?:@[\w.-]+\/)?[\w.-]+$/.test(name) || name === '..' || name === '.') {
      throw new Error('Unexpected npm dependency name')
    }
    let base = dir
    let child
    while (base === root || base.startsWith(root + sep)) {
      const candidate = join(base, 'node_modules', name)
      if (existsSync(join(candidate, 'package.json'))) {
        child = candidate
        break
      }
      base = resolve(base, '..')
    }
    if (!child || seen.has(child)) continue
    seen.add(child)
    const meta = manifest(child)
    const id = `${meta.name}@${meta.version}`
    if (!indexed.has(id)) {
      indexed.add(id)
      const notices = readdirSync(child, { withFileTypes: true })
        .filter(file => file.isFile() && vendorNotices.test(file.name))
        .map(file => file.name).sort()
      const license = typeof meta.license === 'string' ? meta.license : 'Check upstream terms'
      const supplement = notices.length ? undefined : supplemental(meta, child)
      records.push({ name: meta.name, version: meta.version, license, notices, supplement })
      if (supplement) {
        const body = readFileSync(join(root, supplement), 'utf8')
        output.push(`----- ${id} / supplemental notice from ${supplement} -----\n\n` + body)
      }
      for (const file of notices) {
        output.push(`----- ${id} / ${file} -----\n\n` + readFileSync(join(child, file), 'utf8'))
      }
    }
    visit(child, meta)
  }
}

for (const filename of ['diceui-mention-0.8.0.txt', 'unique-names-generator-4.7.1.txt']) {
  output.push(`----- ${filename} -----\n\n` + readFileSync(join(root, 'third-party', filename), 'utf8'))
}
visit(root, manifest(root))
for (const name of ['@fontsource/inter', '@fontsource/jetbrains-mono', 'monaco-editor', 'next', 'react']) {
  if (!records.some(item => item.name === name && item.notices.length > 0)) {
    throw new Error('Missing required web component notices')
  }
}
const dest = join(root, '.next/standalone/notices')
mkdirSync(dest, { recursive: true })
writeFileSync(join(dest, 'web-packages.json'), JSON.stringify(records, null, 2) + '\n')
writeFileSync(join(dest, 'web-licenses.txt'), output.join('\n\n') + '\n')
