// Modified for the self-hosted version of ModuleX.
import { create } from 'zustand'

/**
 * App-shell UI state. Deliberately MEMORY-ONLY (no persistence): the panel
 * resets to open on every reload.
 *
 * - showPanel: the 240px second panel, desktop (>=640px) only concern.
 * - showRail: the 68px nav rail, mobile (<640px) only concern — on desktop
 *   the rail is permanently visible and no code path can hide it.
 */
interface ShellState {
  showPanel: boolean
  showRail: boolean
  setShowPanel: (showPanel: boolean) => void
  togglePanel: () => void
  setShowRail: (showRail: boolean) => void
  toggleRail: () => void
}

export const useShellStore = create<ShellState>()(set => ({
  showPanel: true,
  showRail: false,
  setShowPanel: showPanel => set({ showPanel }),
  togglePanel: () => set(state => ({ showPanel: !state.showPanel })),
  setShowRail: showRail => set({ showRail }),
  toggleRail: () => set(state => ({ showRail: !state.showRail }))
}))
