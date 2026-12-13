'use client'

import * as React from 'react'
import { Download, FileQuestion } from 'lucide-react'
import { Button } from '@/components/ui/button'

/** Object-URL lifecycle for a Blob — created per blob, revoked on change/unmount. */
function useBlobUrl(blob: Blob | undefined): string | null {
  const [url, setUrl] = React.useState<string | null>(null)
  React.useEffect(() => {
    if (!blob) {
      setUrl(null)
      return
    }
    const next = URL.createObjectURL(blob)
    setUrl(next)
    return () => URL.revokeObjectURL(next)
  }, [blob])
  return url
}

export function ImageViewer({ blob, alt }: { blob: Blob; alt: string }) {
  const url = useBlobUrl(blob)
  if (!url) return null
  return (
    <div className="flex h-full items-center justify-center overflow-auto p-4">
      {/* eslint-disable-next-line @next/next/no-img-element -- blob URL, next/image cannot optimize it */}
      <img src={url} alt={alt} className="max-h-full max-w-full object-contain" />
    </div>
  )
}

/** Browser-native PDF rendering — no pdf.js canvas pipeline in v1. */
export function PdfViewer({ blob }: { blob: Blob }) {
  const url = useBlobUrl(blob)
  if (!url) return null
  return (
    <object data={url} type="application/pdf" className="h-full w-full" aria-label="PDF preview">
      <p className="p-4 text-sm text-muted-foreground">
        This browser can&apos;t display PDFs inline — download the file to view it.
      </p>
    </object>
  )
}

export function MediaPlayer({ blob, kind }: { blob: Blob; kind: 'audio' | 'video' }) {
  const url = useBlobUrl(blob)
  if (!url) return null
  if (kind === 'audio') {
    return (
      <div className="flex h-full items-center justify-center p-6">
        <audio controls src={url} className="w-full max-w-xl" />
      </div>
    )
  }
  return (
    <div className="flex h-full items-center justify-center bg-black/90 p-4">
      {/* eslint-disable-next-line jsx-a11y/media-has-caption -- user-uploaded media has no track source */}
      <video controls src={url} className="max-h-full max-w-full" />
    </div>
  )
}

/** Fully sandboxed (no scripts, no same-origin) render of the LIVE html source. */
export function HtmlPreview({ source }: { source: string }) {
  return (
    <iframe
      sandbox=""
      srcDoc={source}
      title="HTML preview"
      className="h-full w-full border-0 bg-white"
    />
  )
}

/** SVG preview from live source text — <img> context, so embedded scripts never run. */
export function SvgPreview({ source }: { source: string }) {
  const blob = React.useMemo(() => new Blob([source], { type: 'image/svg+xml' }), [source])
  return <ImageViewer blob={blob} alt="SVG preview" />
}

export function NoPreviewFallback({
  fileName,
  onDownload,
}: {
  fileName: string
  onDownload: () => void
}) {
  return (
    <div className="flex h-full flex-col items-center justify-center gap-3 p-6 text-center">
      <div className="flex h-10 w-10 items-center justify-center rounded-full bg-fill-2 text-muted-foreground">
        <FileQuestion size={18} strokeWidth={1.5} aria-hidden="true" />
      </div>
      <div>
        <p className="text-sm font-medium">No preview available</p>
        <p className="mt-1 font-mono text-xs text-muted-foreground">{fileName}</p>
      </div>
      <Button type="button" variant="outline" size="sm" onClick={onDownload}>
        <Download size={14} strokeWidth={1.5} aria-hidden="true" />
        Download
      </Button>
    </div>
  )
}
