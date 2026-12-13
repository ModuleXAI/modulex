/**
 * Chat attachment type registry — ported from the reference's master
 * ext→mime→convert→category table (utils/attachments.tsx), trimmed to the
 * categories v1 actually converts CLIENT-SIDE:
 *   - text/code  → FileReader.readAsText (instant)
 *   - image      → local data-URL preview (never sent to the model in v1,
 *                  matching the reference build, whose image_url send is
 *                  disabled)
 *   - pdf        → lazy pdf.js text extraction (approved deviation from the
 *                  reference's server-side `documents` extractor)
 * Office/EPUB/audio/video/web stay EXCLUDED — they need extraction/
 * transcription backends we don't have; unknown types get the reference's
 * honest "not a supported file type" toast.
 *
 * ── Future backend (design note, approved 2026-07-17) ────────────────────
 * File upload/persistence will later land on an Azure Blob-style object
 * store. v1 is deliberately structured so that backend is an ADD, not a
 * rewrite: `Attachment` is upload-ready (id/name/mime/size/status/content/
 * preview + `remoteUrl` reserved for the blob ref), every attach path runs
 * through the `useAttachments` state machine (where the upload step slots
 * in), and send-path folding is isolated in `foldAttachmentsIntoMessage`
 * (the one place that switches to real refs later).
 */

export type AttachmentCategory = 'text' | 'code' | 'image' | 'document' | 'clipboard'
export type AttachmentConvert = 'text' | 'image' | 'pdf'

export interface Attachment {
  id: string
  name: string
  mime: string
  size: number
  category: AttachmentCategory
  /** Coarse reference-parity type driving chip/preview rendering. */
  type: 'file' | 'image' | 'clipboard'
  status: 'loading' | 'done' | 'error'
  /** Extracted text ('' for images). */
  content: string
  /** Image data-URL in v1; later the hosted preview URL. */
  preview: string
  /** ~chars/4 rough token estimate of `content` (approved simplification). */
  tokenEstimate: number
  /** Reserved for the future object-storage blob ref; always null in v1. */
  remoteUrl: string | null
  createdAt: number
}

interface AttachmentTypeInfo {
  mime: string
  category: AttachmentCategory
  convert: AttachmentConvert
}

const TEXT = (mime: string): AttachmentTypeInfo => ({ mime, category: 'text', convert: 'text' })
const CODE = (mime: string): AttachmentTypeInfo => ({ mime, category: 'code', convert: 'text' })
const IMAGE = (mime: string): AttachmentTypeInfo => ({ mime, category: 'image', convert: 'image' })

/** ext (lowercase, no dot) → type info. */
export const ATTACHMENT_TYPES: Record<string, AttachmentTypeInfo> = {
  // text
  txt: TEXT('text/plain'),
  md: TEXT('text/markdown'),
  markdown: TEXT('text/markdown'),
  csv: TEXT('text/csv'),
  tsv: TEXT('text/tab-separated-values'),
  log: TEXT('text/plain'),
  json: TEXT('application/json'),
  xml: TEXT('application/xml'),
  yaml: TEXT('application/yaml'),
  yml: TEXT('application/yaml'),
  toml: TEXT('text/plain'),
  ini: TEXT('text/plain'),
  html: TEXT('text/html'),
  htm: TEXT('text/html'),
  css: TEXT('text/css'),
  // code
  js: CODE('text/javascript'),
  jsx: CODE('text/javascript'),
  ts: CODE('text/typescript'),
  tsx: CODE('text/typescript'),
  py: CODE('text/x-python'),
  rb: CODE('text/x-ruby'),
  go: CODE('text/x-go'),
  rs: CODE('text/x-rust'),
  java: CODE('text/x-java-source'),
  kt: CODE('text/x-kotlin'),
  c: CODE('text/x-c'),
  h: CODE('text/x-c'),
  cpp: CODE('text/x-c++'),
  hpp: CODE('text/x-c++'),
  cs: CODE('text/x-csharp'),
  php: CODE('text/x-php'),
  swift: CODE('text/x-swift'),
  sh: CODE('text/x-shellscript'),
  bash: CODE('text/x-shellscript'),
  zsh: CODE('text/x-shellscript'),
  sql: CODE('application/sql'),
  r: CODE('text/x-r'),
  scala: CODE('text/x-scala'),
  dart: CODE('text/x-dart'),
  lua: CODE('text/x-lua'),
  pl: CODE('text/x-perl'),
  vue: CODE('text/x-vue'),
  svelte: CODE('text/x-svelte'),
  graphql: CODE('application/graphql'),
  prisma: CODE('text/plain'),
  // image (must be browser-renderable as data-URL — heic etc. excluded)
  jpg: IMAGE('image/jpeg'),
  jpeg: IMAGE('image/jpeg'),
  png: IMAGE('image/png'),
  webp: IMAGE('image/webp'),
  gif: IMAGE('image/gif'),
  avif: IMAGE('image/avif'),
  bmp: IMAGE('image/bmp'),
  svg: IMAGE('image/svg+xml'),
  // document
  pdf: { mime: 'application/pdf', category: 'document', convert: 'pdf' },
}

/** Approved v1 limits: 20MB/file hard cap; >100k extracted chars warns. */
export const MAX_ATTACHMENT_BYTES = 20 * 1024 * 1024
export const CONTENT_WARN_CHARS = 100_000

/** Reference paste threshold: pasted text longer than this prompts the
 * paste-as-text / add-to-attachment menu (EditorSimple's 1750). */
export const LONG_PASTE_CHARS = 1750

export function getAttachmentTypeByName(name: string): AttachmentTypeInfo | null {
  const ext = name.split('.').pop()?.toLowerCase() ?? ''
  return ATTACHMENT_TYPES[ext] ?? null
}

/** react-dropzone `accept` map: mime → ['.ext', …] (reference picker builder). */
export function getAttachmentPickerAccept(): Record<string, string[]> {
  const accept: Record<string, string[]> = {}
  for (const [ext, info] of Object.entries(ATTACHMENT_TYPES)) {
    ;(accept[info.mime] ??= []).push(`.${ext}`)
  }
  return accept
}

export function estimateTokens(content: string): number {
  return Math.ceil(content.length / 4)
}

/** Reference BoxAttachment label map, trimmed to v1 categories. */
export function getAttachmentCategoryLabel(category: AttachmentCategory): string {
  switch (category) {
    case 'text':
      return 'Text'
    case 'code':
      return 'Code'
    case 'image':
      return 'Image'
    case 'document':
      return 'Document'
    case 'clipboard':
      return 'Clipboard'
  }
}

/**
 * Send-path folding — the reference's createContent grammar 1:1: textual
 * attachments ride the message string as fenced blocks; images never enter
 * the payload in v1. THE single place a future upload backend swaps text
 * folding for real attachment refs.
 */
export function foldAttachmentsIntoMessage(text: string, attachments: Attachment[]): string {
  const textual = attachments.filter(
    a => a.status === 'done' && a.category !== 'image' && a.content.length > 0
  )
  if (textual.length === 0) return text
  if (textual.length === 1) {
    const [only] = textual
    if (!text.trim()) return `${text}${only.content}`
    return `${text} \n\n\`\`\`\n${only.content}\n\`\`\``
  }
  return (
    text +
    textual
      .map((a, i) => ` \n### Document ${i + 1}:\n\`\`\`\n${a.content}\n\`\`\``)
      .join('')
  )
}
