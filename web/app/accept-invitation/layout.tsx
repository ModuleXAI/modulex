import { ContentScreen } from '@/components/shell/content-screen'
import { SectionShell } from '@/components/shell/section-shell'
import type { Metadata } from 'next'

export const metadata: Metadata = { title: 'Accept invitation' }

export default function AcceptInvitationLayout({
  children
}: {
  children: React.ReactNode
}) {
  return (
    <SectionShell>
      <ContentScreen>{children}</ContentScreen>
    </SectionShell>
  )
}
