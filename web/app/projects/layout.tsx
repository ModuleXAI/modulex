import { ContentScreen } from '@/components/shell/content-screen'
import { ProjectsPanel } from '@/components/shell/panels/projects-panel'
import { SectionShell } from '@/components/shell/section-shell'
import type { Metadata } from 'next'

export const metadata: Metadata = { title: 'Projects' }

export default function ProjectsLayout({ children }: { children: React.ReactNode }) {
  return (
    <SectionShell panel={<ProjectsPanel />}>
      <ContentScreen>{children}</ContentScreen>
    </SectionShell>
  )
}
