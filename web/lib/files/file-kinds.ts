/**
 * File-kind dispatch for the Files workspace: extension (then MIME) → how the
 * editor/preview pane treats the file. Extension wins over content_type —
 * uploads frequently carry application/octet-stream for perfectly good text.
 */

export type FileKind =
  | 'code' // Monaco-editable text (plain text, config, source code)
  | 'markdown' // Monaco source + rendered preview toggle
  | 'csv' // Monaco source (size-gated) + table preview toggle
  | 'html' // Monaco source + sandboxed rendered preview toggle
  | 'svg' // Monaco XML source + image preview toggle
  | 'image'
  | 'pdf'
  | 'audio'
  | 'video'
  | 'binary'

export interface FileKindInfo {
  kind: FileKind
  /** Monaco language id — present only on text-backed kinds. */
  language?: string
}

/** CSV above this edits poorly (Monaco + live table) — falls back to a read-only table. */
export const CSV_EDIT_MAX_BYTES = 5 * 1024 * 1024
/** Any text file above this is view-blocked entirely — Monaco chokes long before the 50 MiB upload cap. */
export const TEXT_EDIT_MAX_BYTES = 10 * 1024 * 1024
/**
 * SVG above this is served as a download rather than an inline preview: an SVG
 * can carry script, and objects this large are handed off by a storage redirect
 * that cannot deliver the safety policy the streamed path does. The boundary is
 * mirrored here so the editor offers what the file will actually do.
 */
export const SVG_INLINE_MAX_BYTES = 5 * 1024 * 1024

const CODE = (language: string): FileKindInfo => ({ kind: 'code', language })
const IMAGE: FileKindInfo = { kind: 'image' }
const AUDIO: FileKindInfo = { kind: 'audio' }
const VIDEO: FileKindInfo = { kind: 'video' }

const KIND_BY_EXTENSION: Record<string, FileKindInfo> = {
  // plain text / config
  txt: CODE('plaintext'),
  log: CODE('plaintext'),
  ini: CODE('ini'),
  toml: CODE('ini'),
  conf: CODE('plaintext'),
  // renderable source
  md: { kind: 'markdown', language: 'markdown' },
  markdown: { kind: 'markdown', language: 'markdown' },
  csv: { kind: 'csv', language: 'plaintext' },
  tsv: { kind: 'csv', language: 'plaintext' },
  html: { kind: 'html', language: 'html' },
  htm: { kind: 'html', language: 'html' },
  svg: { kind: 'svg', language: 'xml' },
  // mermaid edits as source; rendering is deferred (later phase)
  mmd: CODE('plaintext'),
  mermaid: CODE('plaintext'),
  // data / markup
  json: CODE('json'),
  jsonl: CODE('plaintext'),
  yaml: CODE('yaml'),
  yml: CODE('yaml'),
  xml: CODE('xml'),
  css: CODE('css'),
  // code
  js: CODE('javascript'),
  jsx: CODE('javascript'),
  mjs: CODE('javascript'),
  cjs: CODE('javascript'),
  ts: CODE('typescript'),
  tsx: CODE('typescript'),
  py: CODE('python'),
  rb: CODE('ruby'),
  go: CODE('go'),
  rs: CODE('rust'),
  java: CODE('java'),
  kt: CODE('kotlin'),
  c: CODE('c'),
  h: CODE('c'),
  cpp: CODE('cpp'),
  hpp: CODE('cpp'),
  cs: CODE('csharp'),
  php: CODE('php'),
  swift: CODE('swift'),
  sh: CODE('shell'),
  bash: CODE('shell'),
  zsh: CODE('shell'),
  sql: CODE('sql'),
  r: CODE('r'),
  scala: CODE('scala'),
  dart: CODE('dart'),
  lua: CODE('lua'),
  pl: CODE('perl'),
  graphql: CODE('graphql'),
  prisma: CODE('plaintext'),
  vue: CODE('html'),
  svelte: CODE('html'),
  // view-only media
  jpg: IMAGE,
  jpeg: IMAGE,
  png: IMAGE,
  webp: IMAGE,
  gif: IMAGE,
  avif: IMAGE,
  bmp: IMAGE,
  ico: IMAGE,
  pdf: { kind: 'pdf' },
  mp3: AUDIO,
  wav: AUDIO,
  m4a: AUDIO,
  ogg: AUDIO,
  flac: AUDIO,
  mp4: VIDEO,
  webm: VIDEO,
  mov: VIDEO,
  m4v: VIDEO,
}

/**
 * Extension only, never any part of the chosen name — this feeds analytics.
 * `dot <= 0` rejects both dotless names (README) and leading-dot names
 * (.gitignore, .acme-secret-config), whose "extension" is the whole name.
 */
export function fileExtension(name: string): string | undefined {
  const dot = name.lastIndexOf('.')
  if (dot <= 0) return undefined
  return name.slice(dot + 1).toLowerCase() || undefined
}

export function classifyFile(name: string, contentType?: string | null): FileKindInfo {
  const ext = fileExtension(name)
  const byExt = ext ? KIND_BY_EXTENSION[ext] : undefined
  if (byExt) return byExt

  const mime = contentType?.toLowerCase() ?? ''
  if (mime.startsWith('image/')) return IMAGE
  if (mime.startsWith('audio/')) return AUDIO
  if (mime.startsWith('video/')) return VIDEO
  if (mime === 'application/pdf') return { kind: 'pdf' }
  if (mime === 'text/markdown') return { kind: 'markdown', language: 'markdown' }
  if (mime === 'text/csv') return { kind: 'csv', language: 'plaintext' }
  if (mime === 'text/html') return { kind: 'html', language: 'html' }
  if (mime.startsWith('text/') || mime === 'application/json') return CODE('plaintext')
  return { kind: 'binary' }
}

/** Text-backed kinds: content decodes as UTF-8 and edits persist via saveContent. */
export function isTextKind(kind: FileKind): boolean {
  return kind === 'code' || kind === 'markdown' || kind === 'csv' || kind === 'html' || kind === 'svg'
}

/** Whether the file opens writable in the editor (CSV and general text are size-gated). */
export function isEditable(info: FileKindInfo, size: number): boolean {
  if (!isTextKind(info.kind)) return false
  if (size > TEXT_EDIT_MAX_BYTES) return false
  if (info.kind === 'csv' && size > CSV_EDIT_MAX_BYTES) return false
  if (info.kind === 'svg' && size > SVG_INLINE_MAX_BYTES) return false
  return true
}

/** Kinds whose source has a rendered form — drives the editor↔preview toggle. */
export function hasPreviewToggle(kind: FileKind): boolean {
  return kind === 'markdown' || kind === 'csv' || kind === 'html' || kind === 'svg'
}

/**
 * Whether an open tab gets the Source/Preview toggle, decided from tab metadata
 * alone. The toggle renders in the HeadBar, above and outside EditorPane, so
 * this cannot wait on the content transfer the way the pane's own guard does —
 * a deep-link tab (name '', size 0) simply stays untoggleable until its name
 * resolves.
 */
export function tabHasPreviewToggle(
  name: string,
  contentType: string | null,
  size: number
): boolean {
  if (!name) return false
  if (size > TEXT_EDIT_MAX_BYTES) return false
  const { kind } = classifyFile(name, contentType)
  if (kind === 'svg' && size > SVG_INLINE_MAX_BYTES) return false
  return hasPreviewToggle(kind)
}
