'use client'

/**
 * The single attachment state machine (reference BoxInput.handleOnDrop):
 * every attach path — picker, drag-drop, paste — funnels through `addFiles`,
 * each file converts CONCURRENTLY (fire, don't await) with an optimistic
 * `loading` chip that flips to `done`/is removed on error.
 *
 * Future object-storage backend slots into `convertFile` (see the TODO) —
 * nothing outside this hook needs to change to add uploads.
 */

import * as React from 'react'
import type { FileRejection } from 'react-dropzone'
import { toast } from 'sonner'
import {
  Attachment,
  CONTENT_WARN_CHARS,
  MAX_ATTACHMENT_BYTES,
  estimateTokens,
  getAttachmentTypeByName,
} from './attachment-types'
import { extractPdfText } from './extract-pdf'

/**
 * Dropzone `onDropRejected` feedback — rejected files never reach addFiles
 * (the accept map filters first), so they need their own toasts.
 */
export function notifyRejectedFiles(rejections: readonly FileRejection[]) {
  for (const rejection of rejections) {
    if (rejection.errors.some(e => e.code === 'file-too-large')) {
      toast.error(`"${rejection.file.name}" is too large`, {
        description: 'The limit is 20MB per file.',
      })
    } else {
      toast.error(`"${rejection.file.name}" is not a supported file type.`)
    }
  }
}

function seedAttachment(file: File, partial: Partial<Attachment>): Attachment {
  return {
    id: crypto.randomUUID(),
    name: file.name,
    mime: file.type || 'application/octet-stream',
    size: file.size,
    category: 'text',
    type: 'file',
    status: 'loading',
    content: '',
    preview: '',
    tokenEstimate: 0,
    remoteUrl: null,
    createdAt: Date.now(),
    ...partial,
  }
}

function readAs(file: File, mode: 'text' | 'dataURL'): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader()
    reader.onload = () => resolve(String(reader.result ?? ''))
    reader.onerror = () => reject(reader.error ?? new Error('read failed'))
    if (mode === 'text') reader.readAsText(file)
    else reader.readAsDataURL(file)
  })
}

function warnIfHuge(name: string, content: string) {
  if (content.length > CONTENT_WARN_CHARS) {
    toast.warning(`"${name}" is very large`, {
      description: 'Its full text is attached and may exceed the model context.',
    })
  }
}

export function useAttachments() {
  const [attachments, setAttachments] = React.useState<Attachment[]>([])

  const patch = React.useCallback((id: string, changes: Partial<Attachment>) => {
    setAttachments(prev => prev.map(a => (a.id === id ? { ...a, ...changes } : a)))
  }, [])

  const remove = React.useCallback((id: string) => {
    setAttachments(prev => prev.filter(a => a.id !== id))
  }, [])

  const convertFile = React.useCallback(
    async (file: File, attachment: Attachment) => {
      const info = getAttachmentTypeByName(file.name)!
      try {
        if (info.convert === 'image') {
          const preview = await readAs(file, 'dataURL')
          // TODO(upload-backend): when the Azure Blob-style store lands, the
          // upload step goes HERE — POST the file, then patch { remoteUrl,
          // preview: hostedUrl } instead of keeping the local data-URL.
          patch(attachment.id, { preview, status: 'done' })
          return
        }
        const content =
          info.convert === 'pdf' ? await extractPdfText(file) : await readAs(file, 'text')
        warnIfHuge(file.name, content)
        // TODO(upload-backend): original-file upload for textual/document
        // attachments also slots in here (patch { remoteUrl }).
        patch(attachment.id, {
          content,
          tokenEstimate: estimateTokens(content),
          status: 'done',
        })
      } catch (error) {
        remove(attachment.id)
        console.error('[attachments] conversion failed:', error)
        toast.error('Could not read file. Please try again.')
      }
    },
    [patch, remove]
  )

  /** The one funnel: picker, drop and paste all call this. */
  const addFiles = React.useCallback(
    (files: File[]) => {
      for (const file of files) {
        const info = getAttachmentTypeByName(file.name)
        if (!info) {
          toast.error(`"${file.name}" is not a supported file type.`)
          continue
        }
        if (file.size > MAX_ATTACHMENT_BYTES) {
          toast.error(`"${file.name}" is too large`, { description: 'The limit is 20MB per file.' })
          continue
        }
        const attachment = seedAttachment(file, {
          category: info.category,
          type: info.category === 'image' ? 'image' : 'file',
          mime: info.mime,
        })
        setAttachments(prev => [...prev, attachment])
        // Reference parity: fire without awaiting — files convert concurrently.
        void convertFile(file, attachment)
      }
    },
    [convertFile]
  )

  /**
   * Long-paste "Add to attachment" (reference handlePasteAsAttachment):
   * clipboard-type attachment named by its first 24 chars, done instantly.
   */
  const addPastedText = React.useCallback((text: string) => {
    warnIfHuge('Pasted text', text)
    // TODO(upload-backend): pasted-text persistence slots in here as well.
    setAttachments(prev => [
      ...prev,
      {
        id: crypto.randomUUID(),
        name: text.slice(0, 24),
        mime: 'text/plain',
        size: new Blob([text]).size,
        category: 'clipboard',
        type: 'clipboard',
        status: 'done',
        content: text,
        preview: '',
        tokenEstimate: estimateTokens(text),
        remoteUrl: null,
        createdAt: Date.now(),
      },
    ])
  }, [])

  /** Preview-dialog "Done": edited content written back, tokens recounted. */
  const updateContent = React.useCallback(
    (id: string, content: string) => {
      patch(id, { content, tokenEstimate: estimateTokens(content) })
    },
    [patch]
  )

  const clear = React.useCallback(() => setAttachments([]), [])

  const isConverting = attachments.some(a => a.status === 'loading')

  return { attachments, addFiles, addPastedText, remove, updateContent, clear, isConverting }
}

export type UseAttachmentsResult = ReturnType<typeof useAttachments>
