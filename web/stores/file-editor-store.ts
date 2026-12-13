import { create } from 'zustand'

/**
 * Per-file editor drafts for the Files workspace. Every entry is keyed by the
 * FILE ID and carries its own baseline — dirtiness, saving state, and save
 * targets never read "the active tab", so edits in one file can never bleed
 * into another. Memory-only: unsaved tails are flushed on close/unmount, not
 * persisted.
 */
export interface FileDraft {
  fileId: string
  /** Live editor buffer. */
  current: string
  /** Content as of the last successful save (or the initial load). */
  baseline: string
  saving: boolean
  saveError: string | null
  savedAt: number | null
}

export const isDraftDirty = (draft: FileDraft | undefined | null): boolean =>
  !!draft && draft.current !== draft.baseline

interface FileEditorState {
  drafts: Record<string, FileDraft>
  /**
   * Seed or refresh a draft from server content. A dirty draft is NEVER
   * clobbered — refetches that land mid-edit lose to the user's buffer. A
   * clean draft advances both buffer and baseline (external change picked up).
   */
  syncFromServer: (fileId: string, text: string) => void
  updateCurrent: (fileId: string, text: string) => void
  markSaving: (fileId: string) => void
  /** Advance the baseline to exactly the content that was sent and accepted. */
  commitSaved: (fileId: string, baseline: string) => void
  failSave: (fileId: string, message: string) => void
  closeDraft: (fileId: string) => void
  clearAll: () => void
}

export const useFileEditorStore = create<FileEditorState>()(set => ({
  drafts: {},

  syncFromServer: (fileId, text) =>
    set(state => {
      const existing = state.drafts[fileId]
      if (existing) {
        if (isDraftDirty(existing) || existing.baseline === text) return state
        return {
          drafts: {
            ...state.drafts,
            [fileId]: { ...existing, current: text, baseline: text },
          },
        }
      }
      return {
        drafts: {
          ...state.drafts,
          [fileId]: {
            fileId,
            current: text,
            baseline: text,
            saving: false,
            saveError: null,
            savedAt: null,
          },
        },
      }
    }),

  updateCurrent: (fileId, text) =>
    set(state => {
      const existing = state.drafts[fileId]
      if (!existing || existing.current === text) return state
      return { drafts: { ...state.drafts, [fileId]: { ...existing, current: text } } }
    }),

  markSaving: fileId =>
    set(state => {
      const existing = state.drafts[fileId]
      if (!existing) return state
      return {
        drafts: {
          ...state.drafts,
          [fileId]: { ...existing, saving: true, saveError: null },
        },
      }
    }),

  commitSaved: (fileId, baseline) =>
    set(state => {
      const existing = state.drafts[fileId]
      if (!existing) return state
      return {
        drafts: {
          ...state.drafts,
          [fileId]: {
            ...existing,
            baseline,
            saving: false,
            saveError: null,
            savedAt: Date.now(),
          },
        },
      }
    }),

  failSave: (fileId, message) =>
    set(state => {
      const existing = state.drafts[fileId]
      if (!existing) return state
      return {
        drafts: {
          ...state.drafts,
          [fileId]: { ...existing, saving: false, saveError: message },
        },
      }
    }),

  closeDraft: fileId =>
    set(state => {
      if (!state.drafts[fileId]) return state
      const drafts = { ...state.drafts }
      delete drafts[fileId]
      return { drafts }
    }),

  clearAll: () => set({ drafts: {} }),
}))
