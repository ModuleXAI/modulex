'use client'

import { useState } from 'react'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
  standardDialogContentClassName,
} from '@/components/ui/dialog'
import { useNotifications } from '@/contexts/notification-context'
import { InvitationDialog } from '@/components/notifications/invitation-dialog'
import { NotificationsList } from '@/components/notifications/notifications-list'
import { markNotificationAsRead } from '@/lib/utils/notification-cache'
import type { Notification, InvitationNotification } from '@/types/notification'

interface NotificationsDialogProps {
  open: boolean
  onOpenChange: (open: boolean) => void
}

export function NotificationsDialog({ open, onOpenChange }: NotificationsDialogProps) {
  const { notifications, unreadCount, isLoading, error, refreshNotifications } = useNotifications()
  const [selectedInvitation, setSelectedInvitation] = useState<InvitationNotification | null>(null)
  const [invitationDialogOpen, setInvitationDialogOpen] = useState(false)

  const handleNotificationClick = (notification: Notification) => {
    if (notification.notification_type === 'invitation') {
      const invitationNotif = notification as InvitationNotification
      setSelectedInvitation(invitationNotif)
      setInvitationDialogOpen(true)
    } else {
      markNotificationAsRead(notification.id)
      refreshNotifications()
    }
  }

  const handleInvitationDialogSuccess = () => {
    refreshNotifications()
  }

  return (
    <>
      <Dialog open={open} onOpenChange={onOpenChange}>
        <DialogContent className={standardDialogContentClassName}>
          <DialogHeader className="px-5 pt-5 pb-4 pr-14 text-left shrink-0">
            <DialogTitle className="text-sm font-medium">Notifications</DialogTitle>
            <DialogDescription className="text-xs text-muted-foreground" aria-live="polite">
              {unreadCount > 0 ? (
                <><span className="tabular-nums">{unreadCount}</span> unread notification{unreadCount > 1 ? 's' : ''}</>
              ) : 'All caught up!'}
            </DialogDescription>
          </DialogHeader>

          <div className="flex-1 min-h-0 overflow-y-auto px-5 pb-5">
            <NotificationsList
              notifications={notifications}
              isLoading={isLoading}
              error={error}
              onNotificationClick={handleNotificationClick}
            />
          </div>
        </DialogContent>
      </Dialog>

      <InvitationDialog
        open={invitationDialogOpen}
        onOpenChange={setInvitationDialogOpen}
        invitation={selectedInvitation}
        onSuccess={handleInvitationDialogSuccess}
      />
    </>
  )
}
