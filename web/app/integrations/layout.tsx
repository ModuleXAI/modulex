import { ContentScreen } from '@/components/shell/content-screen'
import { ToolsPanel } from '@/components/shell/panels/tools-panel'
import { SectionShell } from '@/components/shell/section-shell'
import type { Metadata } from 'next'

export const metadata: Metadata = { title: 'Integrations' }

export default function IntegrationsLayout({ children }: { children: React.ReactNode }) {
  return (
    <SectionShell panel={<ToolsPanel />}>
      <ContentScreen>{children}</ContentScreen>
    </SectionShell>
  )
}
