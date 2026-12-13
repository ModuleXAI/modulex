'use client'

/**
 * Horizontal attachment strip (reference BoxInput attachment row): h-scroll
 * chip rail. In the input it sits above the field with a fill-3 bottom
 * border; on sent messages it renders read-only above the bubble.
 */

import { Attachment } from '@/lib/attachments/attachment-types'
import { cn } from '@/lib/utils'
import { AttachmentChip, AttachmentChipCompact } from './attachment-chip'

export function AttachmentStrip({
  attachments,
  onOpen,
  onRemove,
  className,
  chipVariant = 'full',
}: {
  attachments: Attachment[]
  onOpen?: (attachment: Attachment) => void
  onRemove?: (id: string) => void
  className?: string
  /** `compact` = the side-peek Composer's dense 32px row chips (QA item 7). */
  chipVariant?: 'full' | 'compact'
}) {
  if (attachments.length === 0) return null
  const compact = chipVariant === 'compact'
  return (
    <div className={cn('min-w-0 overflow-x-auto scrollbar-thin', className)}>
      <div className={cn('flex w-max', compact ? 'gap-1.5 p-2' : 'gap-2 p-3')}>
        {attachments.map(attachment =>
          compact ? (
            <AttachmentChipCompact
              key={attachment.id}
              attachment={attachment}
              onClick={onOpen ? () => onOpen(attachment) : undefined}
              onRemove={onRemove ? () => onRemove(attachment.id) : undefined}
            />
          ) : (
            <AttachmentChip
              key={attachment.id}
              attachment={attachment}
              removable={Boolean(onRemove)}
              onClick={onOpen ? () => onOpen(attachment) : undefined}
              onRemove={onRemove ? () => onRemove(attachment.id) : undefined}
            />
          )
        )}
      </div>
    </div>
  )
}
