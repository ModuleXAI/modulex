// Modified for the self-hosted version of ModuleX.
import type { SettingsTab } from '@/stores/settings-dialog-store'

export interface SettingsTabItem {
  value: SettingsTab
  label: string
  description: string
}

export const SETTINGS_DIALOG_LAYOUT = {
  width: 820,
  height: 540,
  navigationWidth: 180,
} as const

export function getTeamColumnVisibility({
  embedded,
  isMobile,
}: {
  embedded: boolean
  isMobile: boolean
}): Record<string, boolean> {
  if (isMobile) {
    return {
      select: false,
      last_active_at: false,
    }
  }

  if (embedded) {
    return {
      select: false,
    }
  }

  return {}
}

export const SETTINGS_TAB_ITEMS: readonly SettingsTabItem[] = [
  {
    value: 'general',
    label: 'General',
    description: 'Manage your profile, theme, and privacy preferences.',
  },
  {
    value: 'team',
    label: 'Team',
    description: 'Manage organization members and invitations.',
  },
  {
    value: 'api-keys',
    label: 'API keys',
    description: 'Create and manage keys for programmatic access.',
  },
  {
    value: 'modulex-mcp',
    label: 'ModuleX MCP',
    description:
      'Publish live workflows, Files, and Knowledge tools to external AI clients.',
  },
]

export type AppearanceTheme = 'system' | 'light' | 'dark' | 'midnight'

export const APPEARANCE_THEMES: readonly {
  value: AppearanceTheme
  label: string
  description: string
}[] = [
  { value: 'system', label: 'System', description: 'Follow your device setting' },
  { value: 'light', label: 'Light', description: 'Use the light palette' },
  { value: 'dark', label: 'Dark', description: 'Use the default dark palette' },
  { value: 'midnight', label: 'Midnight', description: 'Use the deeper Sharp palette' },
]
