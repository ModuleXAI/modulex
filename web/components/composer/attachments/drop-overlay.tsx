'use client'

/**
 * In-box drop state (DELIBERATE deviation from the reference's full-page
 * emoji overlay, per QA 2026-07-18): the chat box itself is the drop target,
 * so the affordance renders INSIDE the composer card — a translucent overlay
 * wash + concise indication, while ComposerSurface shifts its inset hairline
 * to the primary accent. Rendered by ComposerSurface; pointer-events-none so
 * the drop lands on the dropzone wrapper.
 */

import { Paperclip } from 'lucide-react'

export function AttachmentDropOverlay({ active }: { active: boolean }) {
  if (!active) return null
  return (
    <div
      aria-hidden
      className="pointer-events-none absolute inset-0 z-20 flex items-center justify-center gap-2 rounded-[inherit] bg-(--bg-overlay)/90 backdrop-blur-sm"
    >
      <Paperclip size={15} strokeWidth={1.5} className="text-primary" />
      <span className="text-sm font-medium text-(--text-primary)">Drop files here</span>
    </div>
  )
}
