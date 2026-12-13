'use client'

import { useSyncExternalStore } from 'react'

const QUERY = '(min-width: 640px)'

function subscribe(callback: () => void) {
  const mql = window.matchMedia(QUERY)
  mql.addEventListener('change', callback)
  return () => mql.removeEventListener('change', callback)
}

/**
 * Shell breakpoint (640px, Tailwind `sm:`) — the single cutoff the app shell
 * uses for rail/panel behavior, matching the reference shell. SSR assumes
 * desktop; mobile corrects on hydration.
 */
export function useMinSm(): boolean {
  return useSyncExternalStore(
    subscribe,
    () => window.matchMedia(QUERY).matches,
    () => true
  )
}
