// Modified for the self-hosted version of ModuleX.
export const MAX_ATTACHMENT_BYTES = 20 * 1024 * 1024
export const CONTENT_WARN_CHARS = 100_000
export const LONG_PASTE_CHARS = 1750

const labels = {
  clipboard: 'Clipboard', document: 'Document', image: 'Image', code: 'Code', text: 'Text',
}
export type AttachmentCategory = keyof typeof labels

export interface Attachment {
  id: string
  category: AttachmentCategory
  type: 'file' | 'image' | 'clipboard'
  status: 'loading' | 'done' | 'error'
  name: string
  mime: string
  size: number
  content: string
  preview: string
  tokenEstimate: number
  createdAt: number
}

export function getAttachmentCategoryLabel(category: AttachmentCategory) {
  return labels[category]
}

// Only formats that a browser can read locally are available in the picker.
type Format = { mime: string; category: Exclude<AttachmentCategory, 'clipboard'> }
const formats = new Map<string, Format>()
function register(category: Format['category'], groups: Record<string, string>) {
  for (const [mime, extensions] of Object.entries(groups)) {
    for (const ext of extensions.split(' ')) formats.set(ext, { mime, category })
  }
}
register('document', { 'application/pdf': 'pdf' })
register('image', {
  'image/jpeg': 'jpg jpeg', 'image/png': 'png', 'image/gif': 'gif',
  'image/webp': 'webp', 'image/avif': 'avif', 'image/bmp': 'bmp', 'image/svg+xml': 'svg',
})
register('text', {
  'application/json': 'json', 'application/xml': 'xml', 'application/yaml': 'yaml yml',
  'text/plain': 'txt log ini toml', 'text/markdown': 'markdown md', 'text/csv': 'csv',
  'text/tab-separated-values': 'tsv', 'text/html': 'htm html', 'text/css': 'css',
})
register('code', {
  'text/javascript': 'js jsx', 'text/typescript': 'ts tsx', 'text/plain': 'prisma',
  'application/graphql': 'graphql', 'application/sql': 'sql', 'text/x-python': 'py',
  'text/x-shellscript': 'bash zsh sh', 'text/x-ruby': 'rb', 'text/x-rust': 'rs',
  'text/x-java-source': 'java', 'text/x-kotlin': 'kt', 'text/x-csharp': 'cs',
  'text/x-c++': 'cpp hpp', 'text/x-c': 'c h', 'text/x-perl': 'pl',
})
for (const ext of ['go', 'php', 'swift', 'r', 'scala', 'dart', 'lua', 'vue', 'svelte']) {
  register('code', { [`text/x-${ext}`]: ext })
}

export function getAttachmentTypeByName(name: string) {
  const suffix = /\.([a-z0-9]+)$/i.exec(name)?.[1]
  return suffix ? formats.get(suffix.toLowerCase()) ?? null : null
}

export function getAttachmentPickerAccept() {
  const accept: Record<string, string[]> = {}
  for (const [ext, { mime }] of formats) {
    accept[mime] ??= []
    accept[mime].push('.' + ext)
  }
  return accept
}

export function estimateTokens(content: string) {
  return Math.ceil(content.length / 4)
}

// Keep a Markdown document's own code fences inside its enclosing block.
function block(body: string) {
  let length = 3
  for (const run of body.matchAll(/`{3,}/g)) length = Math.max(length, run[0].length + 1)
  const fence = '`'.repeat(length)
  return [fence, body, fence].join('\n')
}

export function foldAttachmentsIntoMessage(text: string, attachments: readonly Attachment[]) {
  const documents = attachments.flatMap(item =>
    item.status === 'done' && item.category !== 'image' && item.type !== 'image' && item.content
      ? [item.content] : []
  )
  if (documents.length === 1 && !text.trim()) return text + documents[0]
  return documents.reduce((message, body, index) => {
    const heading = documents.length > 1 ? `### Document ${index + 1}:` : ''
    return [message + ' ', heading, block(body)].join('\n')
  }, text)
}
