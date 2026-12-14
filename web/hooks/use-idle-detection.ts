// Modified for the self-hosted version of ModuleX.
'use client'

import { useEffect, useRef, useState, useCallback } from 'react'

// 3 minutes of inactivity before user is considered idle
const IDLE_TIMEOUT = 3 * 60 * 1000 // 3 minutes

// Grace period before going idle when tab is hidden
// Users often switch tabs briefly to check something
const TAB_HIDDEN_GRACE_PERIOD = 60 * 1000 // 1 minute

// Throttle activity detection to 1 second
const ACTIVITY_THROTTLE = 1000

interface UseIdleDetectionOptions {
  /** Custom idle timeout in milliseconds (default: 3 minutes) */
  idleTimeout?: number
  /** Callback when idle state changes */
  onIdleChange?: (isIdle: boolean) => void
}

/**
 * Hook to detect user idle state.
 *
 * Detects inactivity based on:
 * - Mouse movements, clicks, keyboard input, touch, scroll (3 min timeout)
 * - Tab visibility (30 second grace period when hidden)
 *
 * Calls onIdleChange callback when idle state changes.
 * Activity detection runs regardless of connection state.
 */
export function useIdleDetection({
  idleTimeout = IDLE_TIMEOUT,
  onIdleChange,
}: UseIdleDetectionOptions = {}) {
  const [isIdle, setIsIdle] = useState(false)
  const timeoutRef = useRef<ReturnType<typeof setTimeout> | null>(null)
  const tabHiddenTimeoutRef = useRef<ReturnType<typeof setTimeout> | null>(null)
  const isIdleRef = useRef(false)

  // Store values in refs to avoid effect re-runs
  const idleTimeoutRef = useRef(idleTimeout)

  const onIdleChangeRef = useRef(onIdleChange)
  useEffect(() => {
    idleTimeoutRef.current = idleTimeout
    onIdleChangeRef.current = onIdleChange
  }, [idleTimeout, onIdleChange])

  // Set user as idle
  const setIdleState = useCallback(() => {
    if (!isIdleRef.current) {
      isIdleRef.current = true
      setIsIdle(true)
      onIdleChangeRef.current?.(true)
    }
  }, [])

  // Set user as active and reset timeout
  const setActiveState = useCallback(() => {
    const wasIdle = isIdleRef.current
    if (wasIdle) {
      isIdleRef.current = false
      setIsIdle(false)
      onIdleChangeRef.current?.(false)
    }

    // Reset timeout (always, to restart the countdown)
    if (timeoutRef.current) {
      clearTimeout(timeoutRef.current)
    }
    timeoutRef.current = setTimeout(setIdleState, idleTimeoutRef.current)
  }, [setIdleState])

  // Activity detection runs always (regardless of connection state)
  useEffect(() => {
    // Activity events to track
    const events = ['mousedown', 'mousemove', 'keydown', 'touchstart', 'scroll']

    let lastActivity = Date.now()
    const handleActivity = () => {
      const now = Date.now()
      if (now - lastActivity > ACTIVITY_THROTTLE) {
        lastActivity = now
        setActiveState()
      }
    }

    // Visibility change handler (tab switch)
    const handleVisibilityChange = () => {
      if (document.hidden) {
        // Tab is hidden - start grace period timer
        // Users often switch tabs briefly, so we wait before going idle
        if (tabHiddenTimeoutRef.current) {
          clearTimeout(tabHiddenTimeoutRef.current)
        }

        // Clear the regular idle timeout while tab is hidden
        if (timeoutRef.current) {
          clearTimeout(timeoutRef.current)
          timeoutRef.current = null
        }

        // Start grace period - go idle after TAB_HIDDEN_GRACE_PERIOD
        tabHiddenTimeoutRef.current = setTimeout(() => {
          if (!isIdleRef.current && document.hidden) {
            isIdleRef.current = true
            setIsIdle(true)
            onIdleChangeRef.current?.(true)
          }
        }, TAB_HIDDEN_GRACE_PERIOD)
      } else {
        // Tab is visible - cancel grace period and set active
        if (tabHiddenTimeoutRef.current) {
          clearTimeout(tabHiddenTimeoutRef.current)
          tabHiddenTimeoutRef.current = null
        }
        setActiveState()
      }
    }

    // Register activity listeners
    events.forEach(event => {
      window.addEventListener(event, handleActivity, { passive: true })
    })
    document.addEventListener('visibilitychange', handleVisibilityChange)

    // Initial timeout - user starts as active
    timeoutRef.current = setTimeout(setIdleState, idleTimeoutRef.current)

    return () => {
      // Cleanup listeners
      events.forEach(event => {
        window.removeEventListener(event, handleActivity)
      })
      document.removeEventListener('visibilitychange', handleVisibilityChange)

      // Clear timeouts
      if (timeoutRef.current) {
        clearTimeout(timeoutRef.current)
        timeoutRef.current = null
      }
      if (tabHiddenTimeoutRef.current) {
        clearTimeout(tabHiddenTimeoutRef.current)
        tabHiddenTimeoutRef.current = null
      }
    }
  }, [setActiveState, setIdleState])

  return { isIdle }
}
