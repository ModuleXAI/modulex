'use client'

import { prefetchBuilderDetails } from '@/hooks/use-builder-details'
import { useEffect } from 'react'

/**
 * Warm builder details as soon as any builder route mounts — the canvas is a
 * lazy chunk, so waiting for its mount serializes chunk download + fetch.
 * Lives outside the panel (which unmounts when toggled closed).
 */
export function BuilderPrefetch() {
  useEffect(() => {
    prefetchBuilderDetails()
  }, [])
  return null
}
