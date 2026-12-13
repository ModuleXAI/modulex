'use client'

import * as React from 'react'
import { ComposerProse } from '@/components/composer/ui/composer-prose'
import { QueryErrorState } from '@/components/ui/query-error-state'
import { CodeEditor } from '@/components/files/code-editor'
import { CsvTable } from '@/components/files/csv-table'
import {
  HtmlPreview,
  ImageViewer,
  MediaPlayer,
  NoPreviewFallback,
  PdfViewer,
  SvgPreview,
} from '@/components/files/viewers'
import { useFileContent } from '@/hooks/use-file-content'
import { isDraftDirty, useFileEditorStore } from '@/stores/file-editor-store'
import {
  SVG_INLINE_MAX_BYTES,
  TEXT_EDIT_MAX_BYTES,
  classifyFile,
  fileExtension,
  hasPreviewToggle,
  isEditable,
} from '@/lib/files/file-kinds'
import { formatFileSize } from '@/lib/format'
import type { FileView } from '@/lib/files/view-mode'
import { getErrorMessage } from '@/lib/utils/get-error-message'
import type { FileSaver } from '@/hooks/use-file-editor'
import type { OpenTab } from '@/hooks/use-open-tabs'
import { cn } from '@/lib/utils'

interface EditorPaneProps {
  tab: OpenTab
  canEdit: boolean
  saver: FileSaver
  /** Resolved by the page — the Source/Preview control lives in the HeadBar. */
  view: FileView
  onDownload: () => void
  /** Placeholder/deep-link tabs learn their real name from the content response. */
  onNameResolved: (fileId: string, name: string) => void
  autoFocus?: boolean
}

/**
 * The active tab's editor/preview surface, dispatched by file kind. Edits are
 * keyed to THIS tab's file id at every step: the draft store entry, the
 * schedule call, and Monaco's ⌘S all close over tab.fileId — never "whatever
 * is active when the debounce fires".
 */
export function EditorPane({
  tab,
  canEdit,
  saver,
  view,
  onDownload,
  onNameResolved,
  autoFocus = false,
}: EditorPaneProps) {
  const dirty = useFileEditorStore(state => isDraftDirty(state.drafts[tab.fileId]))
  const contentQuery = useFileContent(tab.fileId, tab.name, tab.contentType, {
    // A dirty buffer must never be raced by a background refetch — the cache
    // is advanced with known text on save instead.
    enabled: !dirty,
  })
  const draft = useFileEditorStore(state => state.drafts[tab.fileId])
  const syncFromServer = useFileEditorStore(state => state.syncFromServer)
  const updateCurrent = useFileEditorStore(state => state.updateCurrent)

  const content = contentQuery.data
  const effectiveName = tab.name || content?.fileName || ''
  const info = classifyFile(effectiveName, tab.contentType ?? content?.contentType ?? null)
  // A deep-link/placeholder tab carries size 0; the transfer's byte count is
  // the authority, so oversize files can't slip past the edit/view gates.
  const effectiveSize = Math.max(tab.size, content?.size ?? 0)

  // Placeholder tabs (deep links) learn their name here. A tab that already
  // has a name is authoritative — a rename must not be reverted by the
  // fileName cached from before it.
  React.useEffect(() => {
    if (content?.fileName && !tab.name) {
      onNameResolved(tab.fileId, content.fileName)
    }
  }, [content?.fileName, tab.fileId, tab.name, onNameResolved])

  React.useEffect(() => {
    if (typeof content?.text === 'string') {
      syncFromServer(tab.fileId, content.text)
    }
  }, [content?.text, tab.fileId, syncFromServer])

  // A dirty draft can outlive its content-cache entry (gc eviction while the
  // tab sits inactive, with the query disabled precisely because it's dirty).
  // The buffer is then the only copy of the user's text — render from it.
  const draftText = draft?.current
  const hasDraft = typeof draftText === 'string'

  const editable = canEdit && isEditable(info, effectiveSize)
  // The HeadBar decides the toggle from tab metadata; this is the render-time
  // guard, which additionally knows the transfer actually produced text.
  const toggleable = hasPreviewToggle(info.kind) && (hasDraft || typeof content?.text === 'string')

  const liveText = draft?.current ?? content?.text ?? ''
  const delimiter = fileExtension(effectiveName) === 'tsv' ? '\t' : ','

  const handleChange = React.useCallback(
    (text: string) => {
      updateCurrent(tab.fileId, text)
      saver.scheduleSave(tab.fileId)
    },
    [tab.fileId, updateCurrent, saver]
  )
  const handleSaveNow = React.useCallback(() => {
    void saver.saveNow(tab.fileId, 'manual')
  }, [tab.fileId, saver])

  if (contentQuery.isLoading && !hasDraft) {
    return <div className="h-full animate-pulse bg-fill-3" />
  }
  if (contentQuery.isError && !hasDraft) {
    return (
      <div className="p-6">
        <QueryErrorState
          title="Failed to load file"
          description={getErrorMessage(contentQuery.error, 'The file may have been archived or removed')}
          onRetry={() => contentQuery.refetch()}
        />
      </div>
    )
  }
  if (!content && !hasDraft) return null

  // ── Binary kinds: view-only ────────────────────────────────────────────────
  if (content?.blob) {
    if (info.kind === 'image') return <ImageViewer blob={content.blob} alt={effectiveName} />
    if (info.kind === 'pdf') return <PdfViewer blob={content.blob} />
    if (info.kind === 'audio' || info.kind === 'video') {
      return <MediaPlayer blob={content.blob} kind={info.kind} />
    }
    return <NoPreviewFallback fileName={effectiveName} onDownload={onDownload} />
  }

  // ── Text kinds ─────────────────────────────────────────────────────────────
  if (!hasDraft && typeof content?.text !== 'string') {
    return <NoPreviewFallback fileName={effectiveName} onDownload={onDownload} />
  }

  // An SVG this large is handed off by a storage redirect that can't carry the
  // safety policy an inline render needs, so it downloads instead of previewing
  // — and Monaco has no business holding megabytes of XML either way.
  if (info.kind === 'svg' && effectiveSize > SVG_INLINE_MAX_BYTES) {
    return <NoPreviewFallback fileName={effectiveName} onDownload={onDownload} />
  }

  // Oversize text: Monaco (and the prose renderers) choke long before the
  // upload cap — CSV keeps its read-only table, the rest fall back honestly.
  if (effectiveSize > TEXT_EDIT_MAX_BYTES) {
    if (info.kind === 'csv') {
      return <CsvTable text={liveText} delimiter={delimiter} />
    }
    return <NoPreviewFallback fileName={effectiveName} onDownload={onDownload} />
  }

  const statusText = draft?.saveError
    ? draft.saveError
    : draft?.saving
      ? 'Saving…'
      : isDraftDirty(draft)
        ? 'Unsaved changes'
        : draft?.savedAt
          ? 'Saved'
          : null

  return (
    <div className="flex h-full min-h-0 flex-col">
      <div className="flex h-8 shrink-0 items-center gap-2 border-b border-fill-3 px-3">
        <span
          className={cn(
            // Save status is prose (Inter, 12px floor); the language·size
            // readout is a technical token and keeps mono.
            'min-w-0 truncate text-xs',
            statusText ? undefined : 'font-mono',
            draft?.saveError ? 'text-destructive' : 'text-(--text-secondary)'
          )}
        >
          {statusText ??
            `${info.language ?? 'text'} · ${effectiveSize === 0 ? '0 B' : formatFileSize(effectiveSize)}`}
        </span>
      </div>

      <div className="min-h-0 flex-1">
        {view === 'preview' && toggleable ? (
          info.kind === 'markdown' ? (
            // The preview reads the LIVE buffer — no refetch between keystrokes.
            <div className="h-full overflow-y-auto px-6 py-4">
              <ComposerProse>{liveText}</ComposerProse>
            </div>
          ) : info.kind === 'csv' ? (
            <CsvTable text={liveText} delimiter={delimiter} />
          ) : info.kind === 'html' ? (
            <HtmlPreview source={liveText} />
          ) : (
            <SvgPreview source={liveText} />
          )
        ) : (
          <CodeEditor
            value={liveText}
            language={info.language ?? 'plaintext'}
            onChange={editable ? handleChange : undefined}
            onSave={editable ? handleSaveNow : undefined}
            readOnly={!editable}
            autoFocus={autoFocus}
          />
        )}
      </div>
    </div>
  )
}
