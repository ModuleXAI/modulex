// Modified for the self-hosted version of ModuleX.
import { create } from 'zustand'

export const SETTINGS_TABS = ['general', 'team', 'api-keys', 'modulex-mcp'] as const

export type SettingsTab = (typeof SETTINGS_TABS)[number]

export type SettingsNavigationIntent =
  | { type: 'close' }
  | { type: 'tab'; tab: SettingsTab }
  | { type: 'organization'; proceed: () => void }

type SettingsNavigationGuard = (intent: SettingsNavigationIntent) => void

interface SettingsDialogState {
  isOpen: boolean
  activeTab: SettingsTab
  controllerMounted: boolean
  navigationGuard: SettingsNavigationGuard | null
  openSettings: (tab?: SettingsTab) => void
  closeSettings: () => void
  setActiveTab: (tab: SettingsTab) => void
  setControllerMounted: (mounted: boolean) => void
  setNavigationGuard: (guard: SettingsNavigationGuard | null) => void
}

export const useSettingsDialogStore = create<SettingsDialogState>()((set, get) => ({
  isOpen: false,
  activeTab: 'general',
  controllerMounted: false,
  navigationGuard: null,
  openSettings: (activeTab = 'general') => {
    const state = get()
    if (state.isOpen && state.navigationGuard && activeTab !== state.activeTab) {
      state.navigationGuard({ type: 'tab', tab: activeTab })
      return
    }
    set({ isOpen: true, activeTab })
  },
  closeSettings: () => {
    const guard = get().navigationGuard
    if (guard) {
      guard({ type: 'close' })
      return
    }
    set({ isOpen: false, activeTab: 'general', navigationGuard: null })
  },
  setActiveTab: activeTab => {
    const state = get()
    if (state.navigationGuard && activeTab !== state.activeTab) {
      state.navigationGuard({ type: 'tab', tab: activeTab })
      return
    }
    set({ activeTab })
  },
  setControllerMounted: controllerMounted => set({ controllerMounted }),
  setNavigationGuard: navigationGuard => set({ navigationGuard }),
}))

export function tryOpenSettingsDialog(tab: SettingsTab = 'general'): boolean {
  const state = useSettingsDialogStore.getState()
  if (!state.controllerMounted) return false
  state.openSettings(tab)
  return true
}

export function tryGuardSettingsNavigation(intent: SettingsNavigationIntent): boolean {
  const guard = useSettingsDialogStore.getState().navigationGuard
  if (!guard) return false
  guard(intent)
  return true
}
