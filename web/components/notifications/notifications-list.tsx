'use client'

import { useMemo } from 'react'
import { motion } from 'motion/react'
import {
  Bell,
  CheckCircle2,
  UserPlus,
  Building2,
  type LucideIcon
} from 'lucide-react'
import { getReadNotificationIds } from '@/lib/utils/notification-cache'
import type { Notification, InvitationNotification } from '@/types/notification'
import { cn } from '@/lib/utils'
import { Skeleton } from '@/components/ui/skeleton'
import { QueryErrorState } from '@/components/ui/query-error-state'

interface NotificationsListProps {
  notifications: Notification[]
  isLoading: boolean
  error: string | null
  onNotificationClick: (notification: Notification) => void
  onRetry?: () => void
  animateIn?: boolean
  sectionsClassName?: string
}

function formatRelativeTime(dateString: string) {
  const date = new Date(dateString)
  const now = new Date()
  const diffMs = now.getTime() - date.getTime()
  const diffMins = Math.floor(diffMs / 60000)
  const diffHours = Math.floor(diffMs / 3600000)
  const diffDays = Math.floor(diffMs / 86400000)

  if (diffMins < 1) return 'Just now'
  if (diffMins < 60) return `${diffMins}m ago`
  if (diffHours < 24) return `${diffHours}h ago`
  if (diffDays < 7) return `${diffDays}d ago`
  return new Intl.DateTimeFormat(undefined, { dateStyle: 'medium' }).format(date)
}

function formatExpirationTime(expiresAt: string) {
  const expireDate = new Date(expiresAt)
  const now = new Date()
  const diffMs = expireDate.getTime() - now.getTime()

  if (diffMs < 0) return 'Expired'

  const diffMins = Math.floor(diffMs / 60000)
  const diffHours = Math.floor(diffMs / 3600000)
  const diffDays = Math.floor(diffMs / 86400000)

  if (diffMins < 60) return `Expires in ${diffMins}m`
  if (diffHours < 24) return `Expires in ${diffHours}h`
  if (diffDays < 7) return `Expires in ${diffDays}d`
  return `Expires ${new Intl.DateTimeFormat(undefined, { dateStyle: 'medium' }).format(expireDate)}`
}

function SectionHeader({ icon: Icon, label }: { icon: LucideIcon; label: string }) {
  return (
    <div className="flex items-center gap-2 px-1">
      <Icon size={14} strokeWidth={1.5} aria-hidden="true" className="text-muted-foreground" />
      <h3 className="text-xs font-semibold text-foreground">{label}</h3>
      <div className="h-px flex-1 bg-linear-to-r from-border to-transparent" />
    </div>
  )
}

function Section({
  animateIn,
  delay,
  children
}: {
  animateIn: boolean
  delay: number
  children: React.ReactNode
}) {
  if (animateIn) {
    return (
      <motion.div
        initial={{ opacity: 0, y: 20 }}
        animate={{ opacity: 1, y: 0 }}
        transition={{ duration: 0.5, delay }}
        className="space-y-1.5 sm:space-y-2"
      >
        {children}
      </motion.div>
    )
  }
  return <div className="space-y-1.5 sm:space-y-2">{children}</div>
}

function NotificationRow({
  notification,
  index,
  isRead,
  onClick
}: {
  notification: Notification
  index: number
  isRead: boolean
  onClick: (notification: Notification) => void
}) {
  return (
    <motion.div
      role="button"
      tabIndex={isRead ? -1 : 0}
      initial={{ opacity: 0, x: -20 }}
      animate={{ opacity: 1, x: 0 }}
      transition={{ duration: 0.3, delay: index * 0.05 }}
      onClick={() => onClick(notification)}
      onKeyDown={(e) => {
        if (!isRead && (e.key === 'Enter' || e.key === ' ')) {
          e.preventDefault()
          onClick(notification)
        }
      }}
      aria-label={`${notification.notification_topic || notification.notification_type}: ${notification.message}`}
      className={cn(
        'group rounded border bg-fill-3 transition-colors duration-200',
        isRead ? 'border-fill-2 opacity-70 cursor-default' : 'border-fill-2 hover:bg-fill-2 focus-visible:shadow-focus cursor-pointer'
      )}
    >
      <div className="p-2 sm:p-2.5">
        <div className="flex items-start gap-2 sm:gap-2.5">
          <div className={cn(
            'w-1.5 h-1.5 rounded-full shrink-0 mt-1',
            isRead ? 'bg-muted-foreground/30' : 'bg-primary'
          )} />
          <div className="flex-1 min-w-0">
            <div className="flex items-start justify-between gap-2 mb-0.5">
              <div className="flex-1 min-w-0">
                <div className="text-xs font-semibold text-foreground truncate">
                  {notification.notification_topic || notification.notification_type}
                </div>
              </div>
              <div className="text-xs font-mono text-muted-foreground shrink-0">
                {formatRelativeTime(notification.notified_at)}
              </div>
            </div>
            <div className="text-xs text-muted-foreground line-clamp-1">
              {notification.message}
            </div>
          </div>
        </div>
      </div>
    </motion.div>
  )
}

export function NotificationsList({
  notifications,
  isLoading,
  error,
  onNotificationClick,
  onRetry,
  animateIn = false,
  sectionsClassName
}: NotificationsListProps) {
  const readIds = useMemo(() => getReadNotificationIds(), [notifications])
  const categorizedNotifications = useMemo(() => {
    const invitations = notifications.filter(n => n.notification_type === 'invitation')
    const organizationNotifs = notifications.filter(n => n.notification_type === 'organization')
    const systemNotifs = notifications.filter(n =>
      n.notification_type !== 'invitation' && n.notification_type !== 'organization'
    )

    return {
      invitations,
      organization: organizationNotifs,
      system: systemNotifs
    }
  }, [notifications])

  if (isLoading) {
    return (
      <div className="w-full space-y-2" role="status" aria-busy="true" aria-label="Loading notifications">
        {[...Array(6)].map((_, i) => (
          <div key={i} aria-hidden="true" className="rounded-lg border border-fill-2 bg-fill-3 p-2.5">
            <div className="flex items-center gap-3">
              <Skeleton className="w-2 h-2 rounded-full shrink-0" />
              <div className="flex-1 space-y-1.5">
                <Skeleton className="h-3 w-2/3" />
                <Skeleton className="h-2.5 w-full" />
              </div>
            </div>
          </div>
        ))}
      </div>
    )
  }

  if (error) {
    return (
      <QueryErrorState
        title="Failed to load notifications"
        description={error}
        onRetry={onRetry}
        className="w-full"
      />
    )
  }

  if (notifications.length === 0) {
    const emptyContent = (
      <div className="flex flex-col items-center gap-3">
        <div className="w-16 h-16 rounded-full bg-primary/10 flex items-center justify-center">
          <CheckCircle2 aria-hidden="true" className="w-8 h-8 text-primary" />
        </div>
        <div>
          <div className="text-sm font-medium mb-1">No notifications</div>
          <div className="text-xs text-muted-foreground">
            You&apos;re all caught up! Check back later for updates.
          </div>
        </div>
      </div>
    )

    if (animateIn) {
      return (
        <motion.div
          className="w-full rounded-lg border border-fill-2 bg-fill-3 p-8 text-center"
          initial={{ opacity: 0, y: 20 }}
          animate={{ opacity: 1, y: 0 }}
          transition={{ duration: 0.5, delay: 0.1 }}
        >
          {emptyContent}
        </motion.div>
      )
    }
    return (
      <div className="w-full rounded-lg border border-fill-2 bg-fill-3 p-8 text-center">
        {emptyContent}
      </div>
    )
  }

  return (
    <div className={cn('w-full space-y-6', sectionsClassName)}>
      {categorizedNotifications.invitations.length > 0 && (
        <Section animateIn={animateIn} delay={0.1}>
          <SectionHeader icon={UserPlus} label="Pending Invitations" />

          {categorizedNotifications.invitations.map((notification, index) => {
            const invitationNotif = notification as InvitationNotification
            return (
              <motion.div
                key={notification.id}
                role="button"
                tabIndex={0}
                initial={{ opacity: 0, x: -20 }}
                animate={{ opacity: 1, x: 0 }}
                transition={{ duration: 0.3, delay: index * 0.05 }}
                onClick={() => onNotificationClick(notification)}
                onKeyDown={(e) => {
                  if (e.key === 'Enter' || e.key === ' ') {
                    e.preventDefault()
                    onNotificationClick(notification)
                  }
                }}
                aria-label={`Open invitation from ${invitationNotif.organization_name}`}
                className="group rounded border border-fill-2 bg-fill-3 hover:bg-fill-2 focus-visible:shadow-focus transition-colors duration-200 cursor-pointer"
              >
                <div className="p-2 sm:p-2.5">
                  <div className="flex items-start gap-2 sm:gap-2.5">
                    <div className="w-1.5 h-1.5 rounded-full bg-primary shrink-0 mt-1" />
                    <div className="flex-1 min-w-0">
                      <div className="flex items-start justify-between gap-2 mb-0.5">
                        <div className="flex-1 min-w-0">
                          <div className="text-xs font-semibold text-foreground truncate">
                            {invitationNotif.organization_name}
                          </div>
                        </div>
                        {invitationNotif.expires_at && (
                          <div className="text-xs font-mono text-muted-foreground shrink-0">
                            {formatExpirationTime(invitationNotif.expires_at)}
                          </div>
                        )}
                      </div>
                      <div className="flex items-center gap-1.5 text-xs text-muted-foreground">
                        <span>Invitation from {invitationNotif.invited_by_email}</span>
                        <span>•</span>
                        <span className="px-1 py-0.5 rounded bg-fill-2 border border-fill-2">
                          {invitationNotif.role}
                        </span>
                      </div>
                    </div>
                  </div>
                </div>
              </motion.div>
            )
          })}
        </Section>
      )}

      {categorizedNotifications.organization.length > 0 && (
        <Section animateIn={animateIn} delay={0.2}>
          <SectionHeader icon={Building2} label="Organization Notifications" />

          {categorizedNotifications.organization.map((notification, index) => (
            <NotificationRow
              key={notification.id}
              notification={notification}
              index={index}
              isRead={readIds.has(notification.id)}
              onClick={onNotificationClick}
            />
          ))}
        </Section>
      )}

      {categorizedNotifications.system.length > 0 && (
        <Section animateIn={animateIn} delay={0.3}>
          <SectionHeader icon={Bell} label="System Notifications" />

          {categorizedNotifications.system.map((notification, index) => (
            <NotificationRow
              key={notification.id}
              notification={notification}
              index={index}
              isRead={readIds.has(notification.id)}
              onClick={onNotificationClick}
            />
          ))}
        </Section>
      )}
    </div>
  )
}
