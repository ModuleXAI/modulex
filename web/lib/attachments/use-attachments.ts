// Modified for the self-hosted version of ModuleX.
'use client'

import { useCallback, useState } from 'react'
import type { FileRejection } from 'react-dropzone'
import { toast } from 'sonner'
import {
  type Attachment,
  CONTENT_WARN_CHARS,
  MAX_ATTACHMENT_BYTES,
  estimateTokens,
  getAttachmentTypeByName,
} from './attachment-types'
import { extractPdfText } from './extract-pdf'

function reject(name: string, oversized: boolean) {
  if (oversized) toast.error(`"${name}" is too large`, { description: 'The limit is 20MB per file.' })
  else toast.error(`"${name}" is not a supported file type.`)
}

export function notifyRejectedFiles(rejections: readonly FileRejection[]) {
  for (const { file, errors } of rejections) {
    reject(file.name, errors.some(({ code }) => code === 'file-too-large'))
  }
}

function textFields(content: string) {
  if (content.length > CONTENT_WARN_CHARS) {
    toast.warning('Large attachment', { description: 'This text may exceed the model context.' })
  }
  return { content, tokenEstimate: estimateTokens(content) }
}

async function readLocal(file: File, entry: Attachment): Promise<Partial<Attachment>> {
  if (entry.type !== 'image') {
    return textFields(await (entry.category === 'document' ? extractPdfText(file) : file.text()))
  }
  // Derive the data URL type from the local image allowlist, never from an upload header.
  const preview = await new Promise<string>((resolve, reject) => {
    const reader = new FileReader()
    reader.onerror = reader.onabort = () => reject(new Error('Image read failed'))
    reader.onload = () => resolve(String(reader.result))
    reader.readAsDataURL(file.slice(0, file.size, entry.mime))
  })
  return { preview }
}

export function useAttachments() {
  const [attachments, set] = useState<Attachment[]>([])
  const remove = useCallback((id: string) => set(list => list.filter(item => item.id !== id)), [])
  const clear = useCallback(() => set([]), [])
  const update = useCallback((id: string, fields: Partial<Attachment>) => {
    // A late result must never restore a removed file or overwrite a new selection.
    set(list => list.map(item => item.id === id ? { ...item, ...fields } : item))
  }, [])
  const updateContent = useCallback((id: string, content: string) => {
    update(id, textFields(content))
  }, [update])

  const addFiles = useCallback((files: File[]) => {
    const pending: [File, Attachment][] = []
    for (const file of files) {
      const format = getAttachmentTypeByName(file.name)
      if (!format || file.size > MAX_ATTACHMENT_BYTES) {
        reject(file.name, file.size > MAX_ATTACHMENT_BYTES)
        continue
      }
      pending.push([file, {
        ...format, name: file.name, size: file.size, id: crypto.randomUUID(),
        type: format.category === 'image' ? 'image' : 'file',
        content: '', preview: '', status: 'loading', tokenEstimate: 0, createdAt: Date.now(),
      }])
    }
    if (!pending.length) return
    set(list => list.concat(pending.map(([, item]) => item)))
    for (const [file, item] of pending) {
      void readLocal(file, item).then(fields => update(item.id, { ...fields, status: 'done' }), () => {
        remove(item.id)
        toast.error('Could not read file. Please try again.')
      })
    }
  }, [remove, update])

  const addPastedText = useCallback((text: string) => {
    if (!text.trim()) return
    const size = new Blob([text]).size
    if (size > MAX_ATTACHMENT_BYTES) return reject('Clipboard', true)
    const entry: Attachment = {
      ...textFields(text), size, name: text.slice(0, 24), mime: 'text/plain', id: crypto.randomUUID(),
      category: 'clipboard', type: 'clipboard', createdAt: Date.now(), status: 'done', preview: '',
    }
    set(list => [...list, entry])
  }, [])

  const isConverting = attachments.some(item => item.status === 'loading')
  return { attachments, addFiles, addPastedText, remove, updateContent, clear, isConverting }
}

export type UseAttachmentsResult = ReturnType<typeof useAttachments>
