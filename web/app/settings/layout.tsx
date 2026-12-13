// Modified for the self-hosted version of ModuleX.
import { ContentScreen } from '@/components/shell/content-screen'
import { SectionShell } from '@/components/shell/section-shell'
import type { Metadata } from 'next'

export const metadata: Metadata = { title: 'Settings' }

/**
 * Settings dialog-bridge routes (/settings + users/mcp) — panel-less
 * chrome behind the SettingsDialog those pages open. The routed sections that
 * used to live here (knowledge/files/browse/analytics/logs) are top-level
 * segments now, each mounting its own panel from its own layout.
 */
export default function SettingsLayout({ children }: { children: React.ReactNode }) {
  return (
    <SectionShell>
      <ContentScreen>{children}</ContentScreen>
    </SectionShell>
  )
}
