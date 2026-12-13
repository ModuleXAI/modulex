'use client'

import { useWorkflowListSeed } from '@/hooks/use-workflows-list-seed'

/**
 * Mounted by the canvas layout (outside the toggleable panel): fills the
 * socket store's workflow list from the warmed REST snapshot while the
 * socket connection is still in flight. See useWorkflowListSeed.
 */
export function CanvasListSeed() {
  useWorkflowListSeed()
  return null
}
