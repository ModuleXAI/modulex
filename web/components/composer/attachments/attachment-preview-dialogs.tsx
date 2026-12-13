'use client'

/**
 * Attachment preview dialogs (reference DialogImagePreview /
 * DialogFilePreview, minus the AI "Modify" transforms — approved cut, needs
 * a rewrite backend we don't have):
 *   - images → 600px lightbox on a fill-2 mat, download action (local
 *     data-URLs can't open externally, so download replaces the reference's
 *     open-in-browser button)
 *   - everything else → editable content dialog with live token estimate,
 *     Remove / Done footer (readOnly mode for chips on sent messages)
 * `AttachmentPreviewDialogs` is the router consumers mount once per surface.
 */

import {
  Dialog,
  DialogContent,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { Button } from '@/components/ui/button'
import { Textarea } from '@/components/ui/textarea'
import { Attachment, estimateTokens } from '@/lib/attachments/attachment-types'
import { Download, Trash2 } from 'lucide-react'
import * as React from 'react'
import { ATTACHMENT_CATEGORY_ICONS } from './attachment-chip'

function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`
}

function ImagePreviewDialog({
  attachment,
  onClose,
}: {
  attachment: Attachment
  onClose: () => void
}) {
  return (
    <Dialog open onOpenChange={open => !open && onClose()}>
      <DialogContent className="sm:max-w-[600px]">
        <DialogHeader>
          <DialogTitle className="flex min-w-0 items-center gap-2 pr-8">
            <span className="min-w-0 truncate">{attachment.name}</span>
            <a
              href={attachment.preview}
              download={attachment.name}
              aria-label={`Download "${attachment.name}"`}
              className="surface-trigger flex h-6 w-6 shrink-0 items-center justify-center rounded-sm text-(--text-secondary)"
            >
              <Download size={13} strokeWidth={1.5} aria-hidden />
            </a>
          </DialogTitle>
        </DialogHeader>
        <div className="flex items-center justify-center rounded-lg bg-fill-2 p-2">
          {/* Local data-URL preview — next/image has nothing to optimize here. */}
          {/* eslint-disable-next-line @next/next/no-img-element */}
          <img
            src={attachment.preview}
            alt={attachment.name}
            className="max-h-[568px] max-w-full rounded-md object-contain"
          />
        </div>
      </DialogContent>
    </Dialog>
  )
}

function FilePreviewDialog({
  attachment,
  onClose,
  onConfirm,
  onRemove,
  readOnly = false,
}: {
  attachment: Attachment
  onClose: () => void
  onConfirm?: (content: string) => void
  onRemove?: () => void
  readOnly?: boolean
}) {
  // Fresh mount per attachment (parent renders conditionally), so plain
  // initial state is enough — no sync effect needed.
  const [draft, setDraft] = React.useState(attachment.content)
  const { Icon } = ATTACHMENT_CATEGORY_ICONS[attachment.category]
  const showRemove = !readOnly && Boolean(onRemove)

  // Reference DialogFilePreview structure: title top-left; a file-info card
  // (icon + name + token count) and the content card, both rounded-12
  // inside-border fill-secondary → our rounded-xl + fill-2; 400px content
  // area; footer = left utility pill (bg-quaternary → --bg-overlay) holding
  // the ghost/sm Remove, right accent Done.
  return (
    <Dialog open onOpenChange={open => !open && onClose()}>
      <DialogContent className="flex max-h-[calc(100dvh-6rem)] flex-col sm:max-w-[600px]">
        <DialogHeader>
          <DialogTitle className="text-left">Attachment</DialogTitle>
        </DialogHeader>

        <div className="flex min-h-0 flex-col gap-5 overflow-hidden">
          <div className="relative flex items-center gap-2 rounded-xl p-3 before:inside-border before:border-fill-2">
            <Icon
              size={18}
              strokeWidth={1.5}
              className="shrink-0 text-(--text-secondary)"
              aria-hidden
            />
            <div className="flex min-w-0 items-baseline gap-x-2">
              <span className="min-w-0 truncate text-sm font-medium text-(--text-primary)">
                {attachment.name}
              </span>
              <span className="shrink-0 text-sm tabular-nums text-(--text-secondary)">
                ~{estimateTokens(draft).toLocaleString()} tokens · {formatBytes(attachment.size)}
              </span>
            </div>
          </div>

          <div className="relative min-h-0 rounded-xl p-3 before:inside-border before:border-fill-2">
            <Textarea
              value={draft}
              onChange={e => setDraft(e.target.value)}
              readOnly={readOnly}
              aria-label={`Content of "${attachment.name}"`}
              className="h-[400px] max-h-full min-h-0 w-full resize-none rounded-none border-0 bg-transparent px-1 py-0 text-sm leading-relaxed"
            />
          </div>
        </div>

        <DialogFooter className={showRemove ? 'items-center sm:justify-between' : 'items-center'}>
          {showRemove && (
            <div className="relative flex rounded-lg bg-(--bg-overlay) p-1 before:inside-border before:border-fill-2">
              <Button
                type="button"
                variant="ghost"
                size="sm"
                onClick={() => {
                  onRemove?.()
                  onClose()
                }}
              >
                <Trash2 size={13} strokeWidth={1.5} aria-hidden />
                Remove
              </Button>
            </div>
          )}
          <Button
            type="button"
            onClick={() => {
              if (!readOnly) onConfirm?.(draft)
              onClose()
            }}
          >
            Done
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}

/** Router: image → lightbox, everything else → content dialog. */
export function AttachmentPreviewDialogs({
  attachment,
  onClose,
  onConfirm,
  onRemove,
  readOnly = false,
}: {
  attachment: Attachment | null
  onClose: () => void
  onConfirm?: (id: string, content: string) => void
  onRemove?: (id: string) => void
  readOnly?: boolean
}) {
  if (!attachment) return null
  if (attachment.type === 'image') {
    return <ImagePreviewDialog key={attachment.id} attachment={attachment} onClose={onClose} />
  }
  return (
    <FilePreviewDialog
      key={attachment.id}
      attachment={attachment}
      onClose={onClose}
      onConfirm={onConfirm ? content => onConfirm(attachment.id, content) : undefined}
      onRemove={onRemove ? () => onRemove(attachment.id) : undefined}
      readOnly={readOnly}
    />
  )
}
