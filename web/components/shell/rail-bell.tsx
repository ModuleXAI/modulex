'use client'

import { NotificationsDialog } from '@/components/notifications/notifications-dialog'
import { useNotifications } from '@/contexts/notification-context'
import { track } from '@/lib/analytics'
import { Bell } from 'lucide-react'
import React from 'react'

/**
 * Rail-bottom notifications bell — the primary trigger for the notifications
 * DIALOG (approved: notifications are a modal, not a routed page). Carries
 * the unread-count dot; also listed in the avatar menu.
 */
export function RailBell() {
  const { unreadCount } = useNotifications()
  const [open, setOpen] = React.useState(false)

  return (
    <>
      <NotificationsDialog open={open} onOpenChange={setOpen} />
      <button
        type="button"
        onClick={() => {
          track('notifications_opened')
          setOpen(true)
        }}
        aria-label={
          unreadCount > 0
            ? `Notifications: ${unreadCount} unread`
            : 'Notifications'
        }
        className="relative flex size-8 items-center justify-center rounded-full text-(--text-secondary) transition-colors before:inside-border before:border-fill-3 hover:bg-fill-2 hover:text-(--text-primary) focus:outline-none focus-visible:bg-fill-2 focus-visible:shadow-focus"
      >
        <Bell size={16} strokeWidth={1.5} aria-hidden />
        {unreadCount > 0 && (
          <span
            aria-hidden
            className="absolute -right-0.5 -top-0.5 flex h-3.5 min-w-3.5 items-center justify-center rounded-full bg-primary px-1 text-2xs font-semibold leading-none text-on-accent tabular-nums"
          >
            {unreadCount > 9 ? '9+' : unreadCount}
          </span>
        )}
      </button>
    </>
  )
}
