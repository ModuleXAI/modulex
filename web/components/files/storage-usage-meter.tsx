'use client'

import { HardDrive } from 'lucide-react'
import { useStorageUsage } from '@/hooks/use-files'
import { formatFileSize } from '@/lib/format'
import { cn } from '@/lib/utils'

/**
 * Storage usage vs plan cap. The backend endpoint may not exist yet — on any
 * error (404 included) or unexpected shape this renders nothing; nothing else
 * may depend on it.
 */
export function StorageUsageMeter() {
  const { data } = useStorageUsage()
  if (!data) return null

  const { used_bytes, cap_bytes } = data
  const fraction = cap_bytes ? Math.min(used_bytes / cap_bytes, 1) : 0
  // formatFileSize collapses 0 to '—' (a KB "unknown" convention); here 0 is a
  // real value every fresh org starts at.
  const usedLabel = used_bytes === 0 ? '0 B' : formatFileSize(used_bytes)

  return (
    <div className="shrink-0 border-t border-fill-2 p-3">
      <div className="flex items-center gap-1.5 text-2xs text-muted-foreground">
        <HardDrive size={12} strokeWidth={1.5} aria-hidden="true" />
        <span className="tabular-nums">
          {cap_bytes === null
            ? `${usedLabel} used`
            : `${usedLabel} of ${formatFileSize(cap_bytes)} used`}
        </span>
      </div>
      {cap_bytes !== null && (
        <div className="mt-1.5 h-1 overflow-hidden rounded-full bg-fill-2">
          <div
            className={cn(
              'h-full rounded-full',
              fraction >= 0.9 ? 'bg-(--status-danger-1)' : 'bg-primary'
            )}
            style={{ width: `${Math.round(fraction * 100)}%` }}
          />
        </div>
      )}
    </div>
  )
}
