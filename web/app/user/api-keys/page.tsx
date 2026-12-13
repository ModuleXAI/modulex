import { SettingsRouteBridge } from '@/components/settings/settings-route-bridge'

/**
 * Compatibility bridge for bookmarks that predate the Settings migration.
 * API keys now live in the Settings dialog; closing it returns home.
 */
export default function ApiKeysPage() {
  return <SettingsRouteBridge tab="api-keys" />
}
