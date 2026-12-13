'use client'

/**
 * Attachment chip — the reference BoxAttachment 1:1 on Sharp tokens:
 * 100×112 card (w-25 h-28), overlay surface, fill-2 inset hairline,
 * image chips render the preview as a cover background; other categories
 * show icon (swaps to an open-glyph on hover) + 2-line name + category
 * badge. Used removable in the input strip, read-only on sent messages.
 */

import {
  Attachment,
  AttachmentCategory,
  getAttachmentCategoryLabel,
} from '@/lib/attachments/attachment-types'
import { Badge } from '@/components/ui/badge'
import { cn } from '@/lib/utils'
import {
  ArrowUpRight,
  Clipboard,
  Code,
  FileText,
  Image as ImageIcon,
  Loader2,
  Text,
  XCircle,
  type LucideIcon,
} from 'lucide-react'
import * as React from 'react'

/** Reference attachmentTypeConfig: category icon + accent (our hue ramp). */
export const ATTACHMENT_CATEGORY_ICONS: Record<
  AttachmentCategory,
  { Icon: LucideIcon; colorClass: string }
> = {
  text: { Icon: Text, colorClass: 'text-(--hue-amber)' },
  code: { Icon: Code, colorClass: 'text-(--hue-emerald)' },
  document: { Icon: FileText, colorClass: 'text-(--hue-sky)' },
  image: { Icon: ImageIcon, colorClass: 'text-(--hue-purple)' },
  clipboard: { Icon: Clipboard, colorClass: 'text-(--hue-gray)' },
}

export function AttachmentChip({
  attachment,
  removable = false,
  onClick,
  onRemove,
}: {
  attachment: Attachment
  removable?: boolean
  onClick?: () => void
  onRemove?: () => void
}) {
  const loading = attachment.status === 'loading'
  const isImage = attachment.type === 'image'
  const { Icon, colorClass } = ATTACHMENT_CATEGORY_ICONS[attachment.category]

  return (
    <div className="relative shrink-0">
      <button
        type="button"
        onClick={loading ? undefined : onClick}
        aria-label={`Open attachment "${attachment.name}"`}
        className={cn(
          'group/attachment relative flex h-28 w-25 flex-col gap-3 overflow-hidden rounded-xl bg-(--bg-overlay) p-3 text-left shadow-xs transition-colors before:inside-border before:border-fill-2 focus:outline-none focus-visible:shadow-focus',
          removable && 'rounded-tr-[24px]',
          isImage && 'bg-cover bg-center',
          loading && 'cursor-default'
        )}
        style={isImage && attachment.preview ? { backgroundImage: `url(${attachment.preview})` } : undefined}
      >
        {(!isImage || loading) && (
          <>
            <span aria-hidden className="flex h-4 items-center">
              {loading ? (
                <Loader2 size={16} strokeWidth={1.5} className="motion-safe:animate-spin text-(--text-secondary)" />
              ) : (
                <>
                  <Icon size={16} strokeWidth={1.5} className={cn('group-hover/attachment:hidden', colorClass)} />
                  <ArrowUpRight
                    size={16}
                    strokeWidth={1.5}
                    className="hidden text-(--text-secondary) group-hover/attachment:block"
                  />
                </>
              )}
            </span>
            <span className="line-clamp-2 h-8 w-full break-words text-xs font-medium text-(--text-primary)">
              {loading ? 'Reading…' : attachment.name}
            </span>
            <Badge className="mt-auto">{getAttachmentCategoryLabel(attachment.category)}</Badge>
          </>
        )}
      </button>

      {removable && (
        <button
          type="button"
          onClick={onRemove}
          aria-label="Remove attachment"
          className="absolute right-0 top-0 rounded-lg bg-(--bg-overlay) p-0.5 text-(--text-secondary) shadow-xs backdrop-blur-2xl transition-colors before:inside-border before:border-fill-2 hover:text-(--text-primary) focus:outline-none focus-visible:shadow-focus"
        >
          <XCircle size={16} strokeWidth={1.5} aria-hidden />
        </button>
      )}
    </div>
  )
}

/**
 * Compact chip — the side-peek Composer's 348px-width variant (QA item 7):
 * a single 32px row (icon-or-thumb + truncated name + type label + inline
 * remove) with the same overlay surface + fill-2 hairline grammar. Same
 * behaviors: click-to-preview, remove, loading state.
 */
export function AttachmentChipCompact({
  attachment,
  onClick,
  onRemove,
}: {
  attachment: Attachment
  onClick?: () => void
  onRemove?: () => void
}) {
  const loading = attachment.status === 'loading'
  const isImage = attachment.type === 'image'
  const { Icon, colorClass } = ATTACHMENT_CATEGORY_ICONS[attachment.category]

  return (
    <div className="relative flex h-8 max-w-44 shrink-0 items-center gap-1.5 rounded-lg bg-(--bg-overlay) pl-2 pr-1 shadow-xs before:inside-border before:border-fill-2">
      <button
        type="button"
        onClick={loading ? undefined : onClick}
        aria-label={`Open attachment "${attachment.name}"`}
        className={cn(
          'flex min-w-0 items-center gap-1.5 rounded-sm focus:outline-none focus-visible:shadow-focus',
          loading && 'cursor-default'
        )}
      >
        {loading ? (
          <Loader2
            size={13}
            strokeWidth={1.5}
            className="motion-safe:animate-spin shrink-0 text-(--text-secondary)"
            aria-hidden
          />
        ) : isImage && attachment.preview ? (
          // Local data-URL thumb — nothing for next/image to optimize.
          // eslint-disable-next-line @next/next/no-img-element
          <img
            src={attachment.preview}
            alt=""
            aria-hidden
            className="h-5 w-5 shrink-0 rounded-sm object-cover"
          />
        ) : (
          <Icon size={13} strokeWidth={1.5} className={cn('shrink-0', colorClass)} aria-hidden />
        )}
        <span className="min-w-0 truncate text-2xs font-medium text-(--text-primary)">
          {loading ? 'Reading…' : attachment.name}
        </span>
        <span className="shrink-0 text-2xs text-(--text-tier-3)">
          {getAttachmentCategoryLabel(attachment.category)}
        </span>
      </button>
      {onRemove && (
        <button
          type="button"
          onClick={onRemove}
          aria-label="Remove attachment"
          className="shrink-0 rounded-sm p-0.5 text-(--text-tier-3) transition-colors hover:text-(--text-primary) focus:outline-none focus-visible:shadow-focus"
        >
          <XCircle size={14} strokeWidth={1.5} aria-hidden />
        </button>
      )}
    </div>
  )
}
