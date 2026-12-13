const CACHE_KEY = 'modulex_read_notifications'

/**
 * Notification cache system that persists read notification IDs in localStorage.
 * - Only stores IDs, not full notification data
 * - Persists across login/logout
 * - Invitation notifications are NOT cached (handled separately by accept/reject)
 */

export function getReadNotificationIds(): Set<string> {
  if (typeof window === 'undefined') {
    return new Set()
  }

  try {
    const cached = localStorage.getItem(CACHE_KEY)
    if (!cached) {
      return new Set()
    }
    const parsed = JSON.parse(cached) as string[]
    return new Set(parsed)
  } catch (error) {
    console.error('Failed to parse notification cache:', error)
    return new Set()
  }
}

export function markNotificationAsRead(notificationId: string): void {
  if (typeof window === 'undefined') {
    return
  }

  try {
    const readIds = getReadNotificationIds()
    if (readIds.has(notificationId)) {
      return // Already marked as read
    }

    readIds.add(notificationId)
    localStorage.setItem(CACHE_KEY, JSON.stringify(Array.from(readIds)))
  } catch (error) {
    console.error('Failed to mark notification as read:', error)
  }
}
