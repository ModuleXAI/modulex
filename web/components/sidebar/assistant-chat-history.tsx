'use client'

import { useState } from 'react'
import Link from 'next/link'
import { usePathname, useRouter } from 'next/navigation'
import { Loader2, MoreHorizontal, Trash2 } from 'lucide-react'
import { toast } from 'sonner'
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from '@/components/ui/alert-dialog'
import { Checkbox } from '@/components/ui/checkbox'
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu'
import { track } from '@/lib/analytics'
import { panelRowClassName } from '@/components/shell/section-shell'
import { seededEmoji } from '@/lib/seeded-emoji'
import { cn } from '@/lib/utils'
import { statusDotClass } from '@/lib/status-styles'
import {
  useAssistantChats,
  useDeleteAssistantChats,
  usePrefetchAssistantChat,
} from '@/hooks/use-assistant-chats'

/**
 * Assistant chat-history list for the secondary "Assistant" panel.
 *
 * Flat, cursor-paginated list of rows linking to `/chat/{id}`, backed by the
 * React Query `useAssistantChats` infinite query (stale-while-revalidate, with an
 * instant cold paint from the persisted cache). Supports deleting chats two ways:
 * per-row (hover trash) and in bulk (a select mode with checkboxes). Both route
 * through the `useDeleteAssistantChats` mutation (optimistic cache update +
 * rollback on failure); destructive confirms use AlertDialog per the copy
 * conventions.
 */
type PendingDelete =
  | { type: 'single'; id: string; title: string }
  | { type: 'bulk'; ids: string[] }

export function AssistantChatHistory({ filter = '' }: { filter?: string }) {
  const pathname = usePathname()
  const router = useRouter()

  // React Query owns the list snapshot now (org/user scoped via the query key, so
  // an org switch or user change revalidates automatically — no manual reload
  // effects, and no `organization-changed` listener needed here).
  const { data, isPending, fetchNextPage, hasNextPage, isFetchingNextPage } =
    useAssistantChats()
  const deleteChats = useDeleteAssistantChats()
  const prefetchChat = usePrefetchAssistantChat()

  const allChats = data?.pages.flatMap((page) => page.items) ?? []
  // Panel-search filter (reference chats panel): case-insensitive title match
  // over the loaded pages; the searchable title includes the Untitled fallback.
  const needle = filter.trim().toLowerCase()
  const chats = needle
    ? allChats.filter((chat) => (chat.title || 'Untitled').toLowerCase().includes(needle))
    : allChats

  const [selectMode, setSelectMode] = useState(false)
  const [selectedIds, setSelectedIds] = useState<Set<string>>(new Set())
  const [pendingDelete, setPendingDelete] = useState<PendingDelete | null>(null)

  const exitSelectMode = () => {
    setSelectMode(false)
    setSelectedIds(new Set())
  }

  const toggleSelected = (id: string) => {
    setSelectedIds((prev) => {
      const next = new Set(prev)
      if (next.has(id)) next.delete(id)
      else next.add(id)
      return next
    })
  }

  // The visible chat is the route's id; deleting it must route home (the route
  // effect then resets the surface to the new-chat landing).
  const activeChatId = pathname.startsWith('/chat/')
    ? pathname.slice('/chat/'.length)
    : null

  const handleConfirmDelete = () => {
    if (!pendingDelete) return
    const target = pendingDelete
    setPendingDelete(null) // close immediately — the delete is optimistic
    exitSelectMode() // confirming always leaves select mode, regardless of outcome
    const ids = target.type === 'bulk' ? target.ids : [target.id]
    const deletingActive = activeChatId != null && ids.includes(activeChatId)
    if (deletingActive) router.push('/')

    void deleteChats
      .mutateAsync(ids)
      .then(() => {
        ids.forEach((id) => track('chat_deleted', { chat_id: id }))
        toast.success(ids.length === 1 ? 'Chat deleted' : `${ids.length} chats deleted`)
      })
      .catch((err) =>
        toast.error('Failed to delete chat', {
          description: err instanceof Error ? err.message : undefined,
        })
      )
  }

  if (isPending && chats.length === 0) {
    return (
      <div className="px-2 py-2 space-y-1" aria-hidden="true">
        {[0, 1, 2, 3, 4].map((i) => (
          <div key={i} className="h-7 rounded-md bg-fill-3 motion-safe:animate-pulse" />
        ))}
      </div>
    )
  }

  if (chats.length === 0) {
    return (
      <div className="px-3 py-6 text-center text-xs text-muted-foreground italic">
        {needle ? 'No matching chats.' : 'No conversations yet.'}
      </div>
    )
  }

  return (
    <div className="px-1.5 py-1">
      {/* Toolbar: enter select mode, or act on the current selection. */}
      {selectMode ? (
        <div className="mb-1 flex items-center justify-between gap-2 px-1.5 py-1 border-b border-(--border-subtle)">
          <button
            type="button"
            onClick={exitSelectMode}
            className="text-xs text-muted-foreground hover:text-foreground focus-visible:text-foreground transition-colors duration-fast"
          >
            Cancel
          </button>
          <div className="flex items-center gap-2">
            <span className="text-xs text-muted-foreground tabular-nums">
              {selectedIds.size} selected
            </span>
            <button
              type="button"
              disabled={selectedIds.size === 0}
              onClick={() => setPendingDelete({ type: 'bulk', ids: [...selectedIds] })}
              className={cn(
                'inline-flex items-center gap-1 rounded-md px-1.5 py-0.5 text-xs font-medium',
                'text-destructive hover:bg-destructive/10 focus-visible:bg-destructive/10 transition-colors duration-fast',
                'disabled:opacity-50 disabled:pointer-events-none'
              )}
            >
              <Trash2 size={12} strokeWidth={1.5} aria-hidden="true" />
              Delete
            </button>
          </div>
        </div>
      ) : (
        <div className="mb-0.5 flex items-center justify-end px-1.5">
          <button
            type="button"
            onClick={() => setSelectMode(true)}
            className="text-xs text-muted-foreground hover:text-foreground focus-visible:text-foreground transition-colors duration-fast"
          >
            Select
          </button>
        </div>
      )}

      {chats.map((chat) => {
        const href = `/chat/${chat.id}`
        const isActive = pathname === href
        const title = chat.title || 'Untitled'

        if (selectMode) {
          const checked = selectedIds.has(chat.id)
          return (
            <button
              key={chat.id}
              type="button"
              onClick={() => toggleSelected(chat.id)}
              data-selected={isActive || undefined}
              aria-pressed={checked}
              className="menu-item w-full flex items-center gap-2 px-2 py-1.5 rounded-md text-left"
            >
              <Checkbox
                checked={checked}
                tabIndex={-1}
                aria-hidden="true"
                className="pointer-events-none flex-shrink-0"
              />
              <span className="min-w-0 flex-1 truncate text-sm text-(--text-primary)">
                <span className="font-emoji" aria-hidden="true">
                  {seededEmoji(chat.id)}
                </span>{' '}
                {title}
              </span>
              {chat.is_running && (
                <span
                  aria-hidden="true"
                  title="Running"
                  className={cn(
                    'h-1.5 w-1.5 rounded-full flex-shrink-0 motion-safe:animate-pulse',
                    statusDotClass.processing
                  )}
                />
              )}
            </button>
          )
        }

        return (
          // Reference ListMenu row: emoji inline before the title, one
          // truncating text-sm tier-1 span, kebab in a hover-revealed
          // inline slot (invisible w-0 → visible w-4, title slides).
          <div
            key={chat.id}
            className={cn(
              'group/row cursor-pointer overflow-hidden',
              panelRowClassName(isActive)
            )}
          >
            <Link
              href={href}
              prefetch={false}
              onMouseEnter={() => prefetchChat(chat.id)}
              onFocus={() => prefetchChat(chat.id)}
              aria-current={isActive ? 'page' : undefined}
              className="flex h-5 min-w-0 grow items-center gap-x-2 focus:outline-none"
            >
              <span className="min-w-0 truncate">
                <span className="font-emoji" aria-hidden="true">
                  {seededEmoji(chat.id)}
                </span>{' '}
                {title}
              </span>
              {chat.is_running && (
                <span
                  aria-hidden="true"
                  title="Running"
                  className={cn(
                    'h-1.5 w-1.5 rounded-full flex-shrink-0 motion-safe:animate-pulse',
                    statusDotClass.processing
                  )}
                />
              )}
            </Link>
            <div className="invisible flex w-0 shrink-0 items-center group-hover/row:visible group-hover/row:ml-2 group-hover/row:w-4 group-focus-within/row:visible group-focus-within/row:ml-2 group-focus-within/row:w-4 has-data-[state=open]:visible has-data-[state=open]:ml-2 has-data-[state=open]:w-4">
              <DropdownMenu>
                <DropdownMenuTrigger asChild>
                  <button
                    type="button"
                    aria-label={`Actions for "${title}"`}
                    className="text-(--text-secondary) transition-colors hover:text-(--text-primary) focus:outline-none focus-visible:text-(--text-primary)"
                  >
                    <MoreHorizontal size={16} strokeWidth={1.5} aria-hidden="true" />
                  </button>
                </DropdownMenuTrigger>
                <DropdownMenuContent align="end" side="bottom" sideOffset={4} className="min-w-36">
                  <DropdownMenuItem
                    variant="destructive"
                    // Defer one frame so the menu closes (and returns focus) before
                    // the AlertDialog opens — avoids the menu↔dialog focus race.
                    onSelect={() =>
                      requestAnimationFrame(() =>
                        setPendingDelete({ type: 'single', id: chat.id, title })
                      )
                    }
                  >
                    <Trash2 strokeWidth={1.5} aria-hidden="true" />
                    Delete
                  </DropdownMenuItem>
                </DropdownMenuContent>
              </DropdownMenu>
            </div>
          </div>
        )
      })}

      {hasNextPage && (
        <button
          type="button"
          onClick={() => {
            void fetchNextPage()
          }}
          disabled={isFetchingNextPage}
          className={cn(
            'menu-item w-full flex items-center justify-center gap-1.5 px-2 py-1.5 mt-1 text-xs rounded-md',
            'disabled:opacity-60 disabled:cursor-not-allowed'
          )}
        >
          {isFetchingNextPage ? (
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

      <AlertDialog
        open={pendingDelete !== null}
        onOpenChange={(open) => {
          if (!open) setPendingDelete(null)
        }}
      >
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>
              {pendingDelete?.type === 'bulk' ? 'Delete chats?' : 'Delete chat?'}
            </AlertDialogTitle>
            <AlertDialogDescription>
              {pendingDelete?.type === 'bulk'
                ? `This removes ${pendingDelete.ids.length} ${
                    pendingDelete.ids.length === 1 ? 'conversation' : 'conversations'
                  } from your chats.`
                : `This removes “${
                    pendingDelete?.type === 'single' ? pendingDelete.title : ''
                  }” and its messages from your chats.`}
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>Cancel</AlertDialogCancel>
            <AlertDialogAction
              onClick={handleConfirmDelete}
              className="bg-destructive text-destructive-foreground hover:bg-destructive/90"
            >
              Delete
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </div>
  )
}

export default AssistantChatHistory
