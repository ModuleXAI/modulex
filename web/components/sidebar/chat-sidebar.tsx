'use client'

import { Panel, PanelSearch } from '@/components/shell/section-shell'
import { useAssistantChats } from '@/hooks/use-assistant-chats'
import { track } from '@/lib/analytics'
import { Plus } from 'lucide-react'
import { usePathname, useRouter } from 'next/navigation'
import { useState } from 'react'
import { AssistantChatHistory } from './assistant-chat-history'

/** The Chat section's second panel — transparent, on the tier-2 wrapper. */
export function ChatSidebar() {
  const pathname = usePathname()
  const router = useRouter()
  const [query, setQuery] = useState('')

  // Same cached query the history list reads — only used to decide whether
  // the search input has anything to search (reference: hidden when empty).
  const { data } = useAssistantChats()
  const hasChats = (data?.pages[0]?.items.length ?? 0) > 0

  // Faithful clone of the retired SidebarNewButton: reset in-place (the chat surface
  // is mounted here) then navigate to a clean "/" when not already there.
  const handleNewChat = (e: React.MouseEvent) => {
    e.preventDefault()
    e.stopPropagation()
    track('new_chat_clicked')
    window.dispatchEvent(new CustomEvent('reset-to-new-chat'))
    if (pathname !== '/') {
      router.push('/')
    }
  }

  return (
    <Panel
      title="Chats"
      action={
        <button
          type="button"
          onClick={handleNewChat}
          aria-label="New chat"
          className="surface-trigger flex h-7 w-7 items-center justify-center rounded-md text-foreground"
          title="New Chat"
        >
          <Plus size={14} strokeWidth={2} />
        </button>
      }
    >
      {hasChats && <PanelSearch value={query} onChange={setQuery} placeholder="Search" />}

      {/* Assistant chat history — flat, cursor-paginated list reading the
          assistant store. Scroll is owned here (the panel never scrolls). */}
      <div className="min-h-0 grow overflow-y-auto no-scrollbar">
        <AssistantChatHistory filter={query} />
      </div>
    </Panel>
  )
}
