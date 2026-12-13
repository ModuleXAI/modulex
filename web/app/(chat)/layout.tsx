import { ChatSidebar } from '@/components/sidebar/chat-sidebar'
import { ContentScreen } from '@/components/shell/content-screen'
import { SectionShell } from '@/components/shell/section-shell'

/**
 * Chat section — 240px transparent Chats panel + tier-3 content screen
 * (the shell's section row). The old width-event/paddingLeft offset
 * machinery is gone: the panel is in normal flow.
 */
export default function ChatLayout({
  children
}: {
  children: React.ReactNode
}) {
  return (
    <SectionShell panel={<ChatSidebar />}>
      <ContentScreen>{children}</ContentScreen>
    </SectionShell>
  )
}
