/**
 * One-shot signal: "this workflow was just created — open the composer on a
 * fresh new chat instead of auto-loading the user's most-recent chat."
 *
 * Set at the workflow-create call sites (right before navigating to the new
 * builder route) and consumed once by ComposerChat on mount. sessionStorage
 * (not a query param) so it survives the SPA navigation + composer remount
 * without polluting the URL, and is cleared after a single read so a later
 * reload doesn't wipe the user's chat.
 */
const key = (workflowId: string) => `composer:start-fresh:${workflowId}`

export function markComposerStartFresh(workflowId: string): void {
  if (typeof window === 'undefined' || !workflowId) return
  sessionStorage.setItem(key(workflowId), '1')
}

export function consumeComposerStartFresh(workflowId: string): boolean {
  if (typeof window === 'undefined' || !workflowId) return false
  const k = key(workflowId)
  const isFresh = sessionStorage.getItem(k) === '1'
  if (isFresh) sessionStorage.removeItem(k)
  return isFresh
}
