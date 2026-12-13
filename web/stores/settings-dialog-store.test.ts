import { beforeEach, describe, expect, test } from 'bun:test'

import {
  tryGuardSettingsNavigation,
  tryOpenSettingsDialog,
  useSettingsDialogStore,
} from './settings-dialog-store'

beforeEach(() => {
  useSettingsDialogStore.setState({
    isOpen: false,
    activeTab: 'general',
    controllerMounted: false,
    navigationGuard: null,
  })
})

describe('settings dialog store', () => {
  test('opens General by default', () => {
    useSettingsDialogStore.getState().openSettings()

    expect(useSettingsDialogStore.getState().isOpen).toBe(true)
    expect(useSettingsDialogStore.getState().activeTab).toBe('general')
  })

  test('opens a requested tab and changes tabs without closing', () => {
    useSettingsDialogStore.getState().openSettings('modulex-mcp')
    useSettingsDialogStore.getState().setActiveTab('billing')

    expect(useSettingsDialogStore.getState().isOpen).toBe(true)
    expect(useSettingsDialogStore.getState().activeTab).toBe('billing')
  })

  test('closing resets the next opening to General', () => {
    useSettingsDialogStore.getState().openSettings('modulex-mcp')
    useSettingsDialogStore.getState().closeSettings()

    expect(useSettingsDialogStore.getState().isOpen).toBe(false)
    expect(useSettingsDialogStore.getState().activeTab).toBe('general')
  })

  test('defers tab changes and closing while a navigation guard is active', () => {
    const intents: unknown[] = []
    useSettingsDialogStore.getState().openSettings('modulex-mcp')
    useSettingsDialogStore
      .getState()
      .setNavigationGuard(intent => intents.push(intent))

    useSettingsDialogStore.getState().setActiveTab('billing')
    useSettingsDialogStore.getState().closeSettings()

    expect(useSettingsDialogStore.getState().activeTab).toBe('modulex-mcp')
    expect(useSettingsDialogStore.getState().isOpen).toBe(true)
    expect(intents).toEqual([
      { type: 'tab', tab: 'billing' },
      { type: 'close' },
    ])
  })

  test('defers organization changes through the active Settings guard', () => {
    const proceed = () => undefined
    const intents: unknown[] = []
    useSettingsDialogStore
      .getState()
      .setNavigationGuard(intent => intents.push(intent))

    expect(
      tryGuardSettingsNavigation({ type: 'organization', proceed })
    ).toBe(true)
    expect(intents).toEqual([{ type: 'organization', proceed }])

    useSettingsDialogStore.getState().setNavigationGuard(null)
    expect(
      tryGuardSettingsNavigation({ type: 'organization', proceed })
    ).toBe(false)
  })

  test('the imperative opener reports whether a controller can present the dialog', () => {
    expect(tryOpenSettingsDialog('billing')).toBe(false)
    expect(useSettingsDialogStore.getState().isOpen).toBe(false)

    useSettingsDialogStore.getState().setControllerMounted(true)

    expect(tryOpenSettingsDialog('billing')).toBe(true)
    expect(useSettingsDialogStore.getState().isOpen).toBe(true)
    expect(useSettingsDialogStore.getState().activeTab).toBe('billing')
  })
})
