'use client'

import React, { createContext, useContext, useState, useCallback, useEffect, useRef } from 'react'
import { usePathname } from 'next/navigation'
import { fetchNotifications } from '@/lib/api/notifications'
import { getReadNotificationIds } from '@/lib/utils/notification-cache'
import type { Notification, NotificationResponse } from '@/types/notification'

interface NotificationContextType {
  notifications: Notification[]
  unreadCount: number
  isLoading: boolean
  error: string | null
  refreshNotifications: () => Promise<void>
}

const NotificationContext = createContext<NotificationContextType | undefined>(undefined)

export function NotificationProvider({ children }: { children: React.ReactNode }) {
  const pathname = usePathname()
  // /auth/* are unauthenticated routes — fetching notifications there
  // is wasted bandwidth AND surfaces a 401 in DevTools that scares
  // users. Same bypass pattern as components/organization-guard.tsx.
  const isAuthRoute = pathname?.startsWith('/auth') ?? false

  const [notifications, setNotifications] = useState<Notification[]>([])
  const [unreadCount, setUnreadCount] = useState(0)
  const [isLoading, setIsLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const fetchingRef = useRef(false)

  const calculateUnreadCount = useCallback((notificationList: Notification[]) => {
    const readIds = getReadNotificationIds()

    // Count notifications that are NOT in the read cache
    // Invitations are always counted as unread
    const unread = notificationList.filter(notification => {
      if (notification.notification_type === 'invitation') {
        // All invitations are unread (they don't get cached)
        return true
      }
      // Regular notifications are unread if not in cache
      return !readIds.has(notification.id)
    })

    return unread.length
  }, [])

  const refreshNotifications = useCallback(async () => {
    if (fetchingRef.current) {
      return
    }

    fetchingRef.current = true
    setIsLoading(true)
    setError(null)

    try {
      const response: NotificationResponse = await fetchNotifications()

      // Sort notifications:
      // 1. Invitations first (by created_at desc)
      // 2. Then other notifications (by notified_at desc)
      const sortedNotifications = response.notifications.sort((a, b) => {
        const aIsInvitation = a.notification_type === 'invitation'
        const bIsInvitation = b.notification_type === 'invitation'

        // Invitations always come first
        if (aIsInvitation && !bIsInvitation) return -1
        if (!aIsInvitation && bIsInvitation) return 1

        // Within invitations, sort by created_at (newest first)
        if (aIsInvitation && bIsInvitation) {
          return new Date(b.created_at).getTime() - new Date(a.created_at).getTime()
        }

        // For other notifications, sort by notified_at (newest first)
        return new Date(b.notified_at).getTime() - new Date(a.notified_at).getTime()
      })

      setNotifications(sortedNotifications)
      setUnreadCount(calculateUnreadCount(sortedNotifications))
    } catch (err) {
      const errorMessage = err instanceof Error ? err.message : 'Failed to fetch notifications'
      // Only set error if it's not a transient auth error (new user session propagation, not logged in)
      const isTransientAuthError = errorMessage.includes('No authentication token') ||
        errorMessage.includes('Could not validate credentials')
      if (!isTransientAuthError) {
        setError(errorMessage)
      }
      console.error('Failed to fetch notifications:', err)
      // Reset notifications on error
      setNotifications([])
      setUnreadCount(0)
    } finally {
      setIsLoading(false)
      fetchingRef.current = false
    }
  }, [calculateUnreadCount])

  // Store refreshNotifications in ref to avoid listener re-registration
  const refreshNotificationsRef = useRef(refreshNotifications)
  refreshNotificationsRef.current = refreshNotifications

  // Initial fetch on mount - minimal delay for auth initialization
  useEffect(() => {
    if (isAuthRoute) return
    const timer = setTimeout(() => {
      refreshNotificationsRef.current()
    }, 100) // Reduced from 500ms - auth should be ready faster

    return () => clearTimeout(timer)
  }, [isAuthRoute])

  // Listen for organization changes (stable listener, no re-registration)
  useEffect(() => {
    if (isAuthRoute) return
    const handleOrgChange = () => {
      refreshNotificationsRef.current()
    }

    window.addEventListener('organization-changed', handleOrgChange)
    window.addEventListener('organization-cleared', handleOrgChange)

    return () => {
      window.removeEventListener('organization-changed', handleOrgChange)
      window.removeEventListener('organization-cleared', handleOrgChange)
    }
  }, [isAuthRoute])

  const value: NotificationContextType = {
    notifications,
    unreadCount,
    isLoading,
    error,
    refreshNotifications,
  }

  return (
    <NotificationContext.Provider value={value}>
      {children}
    </NotificationContext.Provider>
  )
}

export function useNotifications() {
  const context = useContext(NotificationContext)
  if (context === undefined) {
    // Return default values instead of throwing error
    // This allows components to use the hook even if provider is not available
    return {
      notifications: [],
      unreadCount: 0,
      isLoading: false,
      error: null,
      refreshNotifications: async () => {},
    }
  }
  return context
}
