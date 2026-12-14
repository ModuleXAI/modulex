// Modified for the self-hosted version of ModuleX.
'use client'

/** Keep drag feedback within the active editor. */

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
