import type { Metadata } from 'next'
import { SettingsRouteBridge } from '@/components/settings/settings-route-bridge'

export const metadata: Metadata = { title: 'Team settings' }

export default function Page() {
  return <SettingsRouteBridge tab="team" />
}
