import { ContentScreen } from '@/components/shell/content-screen'
import { MemoryPanel } from '@/components/shell/panels/memory-panel'
import { SectionShell } from '@/components/shell/section-shell'
import type { Metadata } from 'next'

export const metadata: Metadata = { title: 'Knowledge bases' }

export default function KnowledgeLayout({ children }: { children: React.ReactNode }) {
  return (
    <SectionShell panel={<MemoryPanel />}>
      <ContentScreen>{children}</ContentScreen>
    </SectionShell>
  )
}
