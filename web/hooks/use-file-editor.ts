// Modified for the self-hosted version of ModuleX.
'use client'

import * as React from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { toast } from 'sonner'
import { filesAPI } from '@/lib/api/files'
import { filesKeys } from '@/hooks/use-files'
import { fileContentKeys, type FileContent } from '@/hooks/use-file-content'
import { isDraftDirty, useFileEditorStore } from '@/stores/file-editor-store'
import { useAppOrganization } from '@/hooks/use-app-organization'
import { isWorkspaceLimitError } from '@/lib/api/limit-error'
import { handleWorkspaceLimit } from '@/lib/limits/notice'
import { track } from '@/lib/analytics'
import { getErrorMessage } from '@/lib/utils/get-error-message'
import { fileExtension } from '@/lib/files/file-kinds'
import type { FileRecord } from '@/types/files'

export const AUTOSAVE_DEBOUNCE_MS = 1500

export type SaveTrigger = 'auto' | 'manual' | 'flush'

export interface FileSaver {
  /** Debounced autosave. The TARGET FILE ID is captured here, at schedule time. */
  scheduleSave: (fileId: string) => void
  /** Immediate save (⌘S / explicit). Resolves true when the file is clean. */
  saveNow: (fileId: string, trigger?: SaveTrigger) => Promise<boolean>
  /** Cancel any pending debounce and persist the tail (tab close / unmount). */
  flushSave: (fileId: string) => Promise<boolean>
  flushAll: () => Promise<void>
  cancelPending: (fileId: string) => void
}

interface FileSaverOptions {
  /** Tab-metadata refresh after a successful save (new size/updated_at). */
  onSaved?: (record: FileRecord) => void
  /** File-name lookup for analytics (extension only, never the name itself). */
  getFileName?: (fileId: string) => string | undefined
}

/**
 * The single save engine for the Files workspace. Mount ONCE per page.
 *
 * Correctness contract (multi-tab):
 * - Every save targets the fileId it was scheduled with — never "the active
 *   tab" — and reads THAT file's buffer at execution time.
 * - Saves for the same file serialize through a per-file promise chain (the
 *   in-flight mutex); saves for different files run independently.
 * - On success the baseline advances to exactly the content that was sent; if
 *   the buffer moved on mid-flight the file stays dirty and re-schedules.
 * - The content cache is updated with the KNOWN sent text — no refetch is
 *   issued that could race a newly-dirty editor.
 */
export function useFileSaver(options?: FileSaverOptions): FileSaver {
  const queryClient = useQueryClient()
  const { organizationId } = useAppOrganization()

  const orgIdRef = React.useRef(organizationId)
  orgIdRef.current = organizationId
  const optionsRef = React.useRef(options)
  optionsRef.current = options

  const timersRef = React.useRef(new Map<string, ReturnType<typeof setTimeout>>())
  const chainsRef = React.useRef(new Map<string, Promise<boolean>>())
  const errorToastShownRef = React.useRef(new Set<string>())

  const saver = React.useMemo<FileSaver>(() => {
    const clearTimer = (fileId: string) => {
      const timer = timersRef.current.get(fileId)
      if (timer) {
        clearTimeout(timer)
        timersRef.current.delete(fileId)
      }
    }

    const executeSave = async (fileId: string, trigger: SaveTrigger): Promise<boolean> => {
      const store = useFileEditorStore.getState()
      const draft = store.drafts[fileId]
      if (!draft || !isDraftDirty(draft)) return true

      const content = draft.current
      // Pin the org for the whole round trip: a switch mid-flight must not
      // land this tenant's text in the next tenant's cache namespace.
      const orgId = orgIdRef.current
      store.markSaving(fileId)
      try {
        const record = await filesAPI.saveContent(fileId, content)
        useFileEditorStore.getState().commitSaved(fileId, content)
        errorToastShownRef.current.delete(fileId)

        if (orgIdRef.current === orgId) {
          queryClient.setQueryData<FileContent>(fileContentKeys.file(orgId, fileId), prev => ({
            // The fresh record is authoritative — a rename between load and
            // save must not be reverted by the stale cached name.
            fileName: record.original_name ?? prev?.fileName ?? null,
            contentType: record.content_type ?? prev?.contentType ?? 'text/plain',
            size: record.size,
            text: content,
          }))
          // Targeted: only this file's index row and the usage meter can have
          // moved. Patch the row in place — invalidating the index would
          // refetch the whole org listing on EVERY keystroke-debounce.
          queryClient.setQueryData<FileRecord[]>(filesKeys.index(orgId), prev =>
            prev?.map(f => (f.id === record.id ? record : f)) ?? prev
          )
          queryClient.invalidateQueries({ queryKey: filesKeys.usage(orgId) })
        }

        const name = optionsRef.current?.getFileName?.(fileId) ?? record.original_name
        track('file_saved', {
          file_type: fileExtension(name),
          size_bytes: record.size,
          trigger,
        })
        optionsRef.current?.onSaved?.(record)
        return true
      } catch (e) {
        useFileEditorStore.getState().failSave(fileId, getErrorMessage(e, 'Save failed'))
        // One notification per failing file per run of failures — a quota-
        // blocked file autosaves every 1.5s and must not stack toasts.
        const suppressed = trigger === 'auto' && errorToastShownRef.current.has(fileId)
        if (!suppressed) {
          if (isWorkspaceLimitError(e)) {
            handleWorkspaceLimit(e, {
              resourceLabel: 'byte',
            })
          } else {
            // 413 lands here as its plain {detail} message — a fixed request
            // ceiling, not an upgradeable denial.
            toast.error(getErrorMessage(e, 'Failed to save file'))
          }
        }
        errorToastShownRef.current.add(fileId)
        return false
      }
    }

    const runSave = (fileId: string, trigger: SaveTrigger): Promise<boolean> => {
      clearTimer(fileId)
      const prior = chainsRef.current.get(fileId) ?? Promise.resolve(true)
      const next = prior
        .catch(() => false)
        .then(() => executeSave(fileId, trigger))
        .then(ok => {
          // Typing that landed mid-save keeps the loop alive — but only after
          // a SUCCESS; a failing save must not hot-loop.
          const after = useFileEditorStore.getState().drafts[fileId]
          if (ok && isDraftDirty(after) && !timersRef.current.has(fileId)) {
            saver.scheduleSave(fileId)
          }
          return ok
        })
      chainsRef.current.set(fileId, next)
      return next
    }

    return {
      scheduleSave: (fileId: string) => {
        clearTimer(fileId)
        const timer = setTimeout(() => {
          timersRef.current.delete(fileId)
          void runSave(fileId, 'auto')
        }, AUTOSAVE_DEBOUNCE_MS)
        timersRef.current.set(fileId, timer)
      },
      saveNow: (fileId: string, trigger: SaveTrigger = 'manual') => runSave(fileId, trigger),
      flushSave: (fileId: string) => {
        clearTimer(fileId)
        const draft = useFileEditorStore.getState().drafts[fileId]
        if (!isDraftDirty(draft)) return Promise.resolve(true)
        return runSave(fileId, 'flush')
      },
      flushAll: async () => {
        const drafts = useFileEditorStore.getState().drafts
        await Promise.all(
          Object.keys(drafts)
            .filter(fileId => isDraftDirty(drafts[fileId]))
            .map(fileId => saver.flushSave(fileId).catch(() => false))
        )
      },
      cancelPending: clearTimer,
    }
  }, [queryClient])

  // Last-resort net: the native prompt fires ONLY when something is actually
  // unsaved — the in-app confirm + autosave are the real guards.
  React.useEffect(() => {
    const onBeforeUnload = (e: BeforeUnloadEvent) => {
      const drafts = useFileEditorStore.getState().drafts
      if (Object.values(drafts).some(draft => isDraftDirty(draft))) {
        e.preventDefault()
      }
    }
    window.addEventListener('beforeunload', onBeforeUnload)
    return () => window.removeEventListener('beforeunload', onBeforeUnload)
  }, [])

  // Flush the tail when the workspace unmounts (in-app navigation away).
  const saverRef = React.useRef(saver)
  saverRef.current = saver
  React.useEffect(() => {
    const timers = timersRef.current
    return () => {
      for (const timer of timers.values()) clearTimeout(timer)
      timers.clear()
      void saverRef.current.flushAll()
    }
  }, [])

  return saver
}
