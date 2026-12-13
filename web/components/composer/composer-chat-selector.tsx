'use client'

import { memo, useCallback, useState } from 'react'
import { ChevronDown, Loader2, MessageSquare, Plus } from 'lucide-react'

import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover'
import { Separator } from '@/components/ui/separator'
import { cn } from '@/lib/utils'
import { useComposerStore } from '@/stores/composer-store'

interface ComposerChatSelectorProps {
  // Track B: the selector itself no longer fetches per workflow — chats
  // are user-scoped. The prop is retained so the chat header can still
  // pass it down for future per-workflow affordances (e.g. preview-mode
  // labeling in Track C) without forcing a call-site change today.
  workflowId: string
}

// Compact "today / yesterday / N days ago / MMM D" formatter used in the
// chat-list rows. Matches the dropdown's tight typography (text-[10px]).
function formatRelativeDate(dateString: string): string {
  const date = new Date(dateString)
  const now = new Date()
  const diffDays = Math.floor((now.getTime() - date.getTime()) / (1000 * 60 * 60 * 24))

  if (diffDays === 0) return 'Today'
  if (diffDays === 1) return 'Yesterday'
  if (diffDays < 7) return `${diffDays} days ago`
  return new Intl.DateTimeFormat(undefined, { month: 'short', day: 'numeric' }).format(date)
}

export const ComposerChatSelector = memo(function ComposerChatSelector(
  _props: ComposerChatSelectorProps
) {
  const [open, setOpen] = useState(false)

  const currentChatId = useComposerStore((s) => s.currentChatId)
  const currentChatTitle = useComposerStore((s) => s.currentChatTitle)
  const chatHistory = useComposerStore((s) => s.chatHistory)
  const isLoadingHistory = useComposerStore((s) => s.isLoadingHistory)
  const chatHistoryNextCursor = useComposerStore((s) => s.chatHistoryNextCursor)
  const isLoadingMoreHistory = useComposerStore((s) => s.isLoadingMoreHistory)

  const loadChat = useComposerStore((s) => s.loadChat)
  const loadMoreChatHistory = useComposerStore((s) => s.loadMoreChatHistory)
  const startNewChat = useComposerStore((s) => s.startNewChat)

  const handlePickChat = useCallback(
    async (chatId: string) => {
      setOpen(false)
      await loadChat(chatId)
    },
    [loadChat]
  )

  const handleStartNew = useCallback(() => {
    setOpen(false)
    startNewChat()
  }, [startNewChat])

  // Trigger label reflects what the next message will hit:
  //   loaded chat   → that chat's title
  //   fresh new     → "New conversation" (with focus context from the badge)
  const isFreshNew = !currentChatId
  const triggerLabel = isFreshNew
    ? 'New conversation'
    : currentChatTitle || 'Untitled chat'

  // "New conversation" row is the selected state when no chat is loaded.
  // Focus details (focused / unfocused) are owned by the focus badge.
  const newSelected = isFreshNew

  return (
    <div className="flex items-center gap-2">
      <Popover open={open} onOpenChange={setOpen}>
        <PopoverTrigger asChild>
          <button
            type="button"
            disabled={isLoadingHistory}
            aria-label="Switch composer chat"
            className={cn(
              // Figma selector trigger (2:3007/2:3678) — explicit peek chrome
              // replaces .surface-trigger; focus-visible mirrors hover
              // (bg/border shift, no ring) per the ratified focus contract.
              'flex-1 inline-flex items-center justify-between gap-2 h-9 px-[13px] rounded-[9px] min-w-0',
              'bg-(--peek-chip-bg) border border-(--peek-card-border)',
              'transition-colors duration-fast',
              'hover:bg-fill-2 hover:border-(--border-default)',
              'focus-visible:bg-fill-2 focus-visible:border-(--border-default)',
              'data-[state=open]:bg-fill-1 data-[state=open]:border-(--border-default)',
              'disabled:opacity-50 disabled:cursor-not-allowed'
            )}
          >
            <div className="flex items-center gap-2 min-w-0">
              {isLoadingHistory ? (
                <Loader2
                  size={14}
                  strokeWidth={1.5}
                  className="motion-safe:animate-spin flex-shrink-0"
                  aria-hidden="true"
                />
              ) : (
                <span
                  aria-hidden="true"
                  className={cn(
                    // 12px outline-square composer glyph (Figma 2:3008).
                    'h-3 w-3 flex-shrink-0 rounded-[2px] border border-current opacity-70',
                    isFreshNew ? 'text-muted-foreground' : 'text-foreground'
                  )}
                />
              )}
              <span className="truncate text-xs font-medium text-foreground">
                {isLoadingHistory ? 'Loading…' : triggerLabel}
              </span>
            </div>
            <ChevronDown
              size={14}
              strokeWidth={1.5}
              className="text-muted-foreground flex-shrink-0"
              aria-hidden="true"
            />
          </button>
        </PopoverTrigger>
        <PopoverContent
          className="w-72 p-0"
          align="start"
          side="bottom"
          sideOffset={4}
          onOpenAutoFocus={(e) => e.preventDefault()}
        >
          <div className="px-3 py-2 border-b border-fill-2">
            <div className="text-xs font-medium">Conversations</div>
            <div className="text-xs text-muted-foreground mt-0.5">
              Switch to a recent chat or start a new one.
            </div>
          </div>
          <div className="max-h-[360px] overflow-y-auto">
            <div className="p-1.5">
              {/* New conversation — always at top. */}
              <button
                type="button"
                onClick={handleStartNew}
                data-selected={newSelected || undefined}
                className="menu-item w-full flex items-center justify-between px-2 py-1.5 text-xs rounded-md"
              >
                <div className="flex items-center gap-2 min-w-0">
                  <Plus size={14} strokeWidth={1.5} className="text-muted-foreground" />
                  <span className="text-xs">New conversation</span>
                </div>
              </button>

              <Separator className="my-1 opacity-30" />

              {chatHistory.length === 0 && !isLoadingHistory && (
                <div className="px-2 py-1.5 text-xs text-muted-foreground italic">
                  No conversations yet.
                </div>
              )}

              {chatHistory.map((chat) => {
                const selected = chat.id === currentChatId
                return (
                  <button
                    key={chat.id}
                    type="button"
                    onClick={() => handlePickChat(chat.id)}
                    data-selected={selected || undefined}
                    className="menu-item w-full flex items-center justify-between gap-2 px-2 py-1.5 text-xs rounded-md"
                  >
                    <div className="flex items-center gap-2 min-w-0 flex-1">
                      <MessageSquare
                        size={14}
                        strokeWidth={1.5}
                        className="text-muted-foreground flex-shrink-0"
                      />
                      <span className="text-xs truncate flex-1 text-left">
                        {chat.title || 'Untitled'}
                      </span>
                      {chat.is_running && (
                        <span
                          aria-hidden="true"
                          title="Running"
                          className="h-1.5 w-1.5 rounded-full bg-(--status-success-1) flex-shrink-0"
                        />
                      )}
                    </div>
                    <span className="text-2xs text-muted-foreground flex-shrink-0 font-mono tabular-nums">
                      {formatRelativeDate(chat.updated_at)}
                    </span>
                  </button>
                )
              })}

              {/* "Show more" affordance — only when the BE reported more pages. */}
              {chatHistoryNextCursor && (
                <button
                  type="button"
                  onClick={() => {
                    void loadMoreChatHistory()
                  }}
                  disabled={isLoadingMoreHistory}
                  className={cn(
                    'menu-item w-full flex items-center justify-center gap-1.5 px-2 py-1.5 mt-1 text-xs rounded-md',
                    'disabled:opacity-60 disabled:cursor-not-allowed'
                  )}
                >
                  {isLoadingMoreHistory ? (
                    <>
                      <Loader2
                        size={11}
                        strokeWidth={1.5}
                        className="motion-safe:animate-spin"
                        aria-hidden="true"
                      />
                      <span>Loading…</span>
                    </>
                  ) : (
                    <span>Show more</span>
                  )}
                </button>
              )}
            </div>
          </div>
        </PopoverContent>
      </Popover>

      {/* Quick "new chat" button — same behavior as the dropdown's New row.
          Raw button (not Button variant="outline"): the peek-chip chrome must
          own bg/border, which .surface-trigger (unlayered) would override. */}
      <button
        type="button"
        aria-label="Start new chat"
        className={cn(
          'h-8 w-8 flex-shrink-0 inline-flex items-center justify-center rounded-[7px]',
          'bg-(--peek-chip-bg) border border-(--peek-chip-border) text-foreground',
          'transition-colors duration-fast',
          'hover:bg-fill-2 hover:border-(--border-default)',
          'focus-visible:bg-fill-2 focus-visible:border-(--border-default)',
          'disabled:opacity-50 disabled:cursor-not-allowed'
        )}
        onClick={handleStartNew}
        disabled={isLoadingHistory}
      >
        <Plus size={14} strokeWidth={2} aria-hidden="true" />
      </button>
    </div>
  )
})

export default ComposerChatSelector
