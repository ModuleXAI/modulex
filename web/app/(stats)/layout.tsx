import { ContentScreen } from '@/components/shell/content-screen'
import { StatsPanel } from '@/components/shell/panels/stats-panel'
import { SectionShell } from '@/components/shell/section-shell'

/**
 * Stats family — /analytics and /logs share one layout (route group) so the
 * Stats panel survives navigation between them.
 */
export default function StatsLayout({ children }: { children: React.ReactNode }) {
  return (
    <SectionShell panel={<StatsPanel />}>
      <ContentScreen>{children}</ContentScreen>
    </SectionShell>
  )
}
