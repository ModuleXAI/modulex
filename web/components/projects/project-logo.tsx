'use client'

import * as React from 'react'

import { filesAPI } from '@/lib/api/files'
import { cn } from '@/lib/utils'

/**
 * A project's logo, resolved from its `logo_file_id` in org Files. Files are
 * served through an authenticated two-hop download, so there is no static src to
 * hand an <img> — the bytes are fetched once and held as an object URL that is
 * revoked on unmount. Falls back to an initial tile whenever the file is absent,
 * still loading, or fails to resolve.
 */
export function ProjectLogo({
  fileId,
  name,
  size = 32,
  className,
}: {
  fileId: string | null
  name: string
  size?: number
  className?: string
}) {
  // Keyed by the file it resolved so a fileId change reads as "no image yet"
  // without an effect having to synchronously clear state first.
  const [resolved, setResolved] = React.useState<{ fileId: string; url: string } | null>(null)
  const url = resolved && resolved.fileId === fileId ? resolved.url : null

  React.useEffect(() => {
    if (!fileId) return

    let objectUrl: string | null = null
    let cancelled = false

    filesAPI
      .download(fileId)
      .then(({ blob }) => {
        if (cancelled) return
        objectUrl = URL.createObjectURL(blob)
        setResolved({ fileId, url: objectUrl })
      })
      .catch(() => {
        /* falls back to the initial tile */
      })

    return () => {
      cancelled = true
      if (objectUrl) URL.revokeObjectURL(objectUrl)
    }
  }, [fileId])

  const initial = name.trim().charAt(0).toUpperCase() || 'P'

  return (
    <div
      className={cn(
        'flex shrink-0 items-center justify-center overflow-hidden rounded-lg bg-fill-2 text-sm font-medium text-(--text-secondary)',
        className
      )}
      style={{ width: size, height: size }}
      aria-hidden="true"
    >
      {url ? (
        // eslint-disable-next-line @next/next/no-img-element -- blob URL, next/image cannot optimize it
        <img src={url} alt="" className="h-full w-full object-cover" />
      ) : (
        initial
      )}
    </div>
  )
}
