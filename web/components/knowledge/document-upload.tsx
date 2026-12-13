'use client'

import { useRef } from 'react'
import { Upload } from 'lucide-react'
import { cn } from '@/lib/utils'
import type { SupportedFileTypes } from '@/types/knowledge-bases'

/**
 * Compact dropzone. Upload lifecycle (progress, retry, settle) renders as rows
 * in the document list — this surface only accepts files.
 */
export function UploadDropzone({
  supportedTypes,
  onFiles,
  className,
}: {
  supportedTypes: SupportedFileTypes | undefined
  onFiles: (files: File[]) => void
  className?: string
}) {
  const fileInputRef = useRef<HTMLInputElement>(null)

  const extensions = supportedTypes?.extensions
  const extensionsLabel = extensions
    ? extensions.slice(0, 6).map(e => `.${e}`).join(' ') + (extensions.length > 6 ? ' …' : '')
    : null
  const maxMb = supportedTypes?.max_file_size_bytes
    ? Math.floor(supportedTypes.max_file_size_bytes / 1024 / 1024)
    : 50

  return (
    <>
      <div
        role="button"
        tabIndex={0}
        aria-label="Upload files: drop them here or press Enter to browse"
        onClick={() => fileInputRef.current?.click()}
        onKeyDown={e => {
          if (e.key === 'Enter' || e.key === ' ') {
            e.preventDefault()
            fileInputRef.current?.click()
          }
        }}
        className={cn(
          'flex cursor-pointer items-center gap-3 rounded-lg border border-dashed border-fill-2 bg-fill-3 p-3 transition-colors',
          'hover:bg-fill-2 focus:outline-none focus-visible:shadow-focus',
          className
        )}
      >
        <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-fill-2 text-muted-foreground">
          <Upload size={14} strokeWidth={1.5} aria-hidden="true" />
        </div>
        <div className="min-w-0 flex-1">
          <p className="text-xs font-medium">
            <span className="hidden sm:inline">Drop files anywhere in this panel, or click to browse</span>
            <span className="sm:hidden">Tap to select files</span>
          </p>
          <p className="mt-0.5 truncate text-2xs text-muted-foreground">
            {extensionsLabel ? (
              <>
                <span className="font-mono">{extensionsLabel}</span>
                {' · '}
              </>
            ) : null}
            up to {maxMb} MB each
          </p>
        </div>
      </div>

      <input
        ref={fileInputRef}
        type="file"
        multiple
        accept={extensions?.map(e => `.${e}`).join(',')}
        onChange={e => {
          onFiles(Array.from(e.target.files ?? []))
          e.target.value = ''
        }}
        className="hidden"
      />
    </>
  )
}
