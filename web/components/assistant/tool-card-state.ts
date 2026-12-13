'use client'

import { useCallback, useState } from 'react'

/**
 * Expansion state for assistant tool cards, keyed by tool_call_id.
 *
 * The post-`done` transcript reload swaps the optimistic message for the
 * canonical one (different message id), remounting the whole message subtree —
 * plain useState would snap every expanded card shut under the reader's
 * cursor. Wire-provided tool_call_ids survive the reload, so a module-level
 * map keeps the raw-JSON panels open across it. Entries are booleans; the map
 * is session-scoped and never large enough to need eviction.
 */
const openByToolCallId = new Map<string, boolean>()

export function useToolCardOpen(
  toolCallId: string
): [boolean, (open: boolean) => void] {
  const [open, setOpen] = useState(() => openByToolCallId.get(toolCallId) ?? false)
  const set = useCallback(
    (next: boolean) => {
      openByToolCallId.set(toolCallId, next)
      setOpen(next)
    },
    [toolCallId]
  )
  return [open, set]
}
