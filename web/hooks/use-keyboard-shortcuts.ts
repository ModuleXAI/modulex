import { useEffect, useRef, MutableRefObject } from 'react'
import type { Node as FlowNode } from '@xyflow/react'

interface UseKeyboardShortcutsOptions {
  /** Ref to current nodes for duplicate action */
  nodesRef: MutableRefObject<FlowNode[]>
  /** Handler for copy action (Ctrl+C / Cmd+C) */
  onCopy: () => void
  /** Handler for paste action (Ctrl+V / Cmd+V) */
  onPaste: () => void
  /** Handler for undo action (Ctrl+Z / Cmd+Z) */
  onUndo: () => void
  /** Handler for redo action (Ctrl+Shift+Z / Cmd+Shift+Z / Ctrl+Y / Cmd+Y) */
  onRedo: () => void
  /** Whether shortcuts are disabled (e.g., in view-only mode) */
  disabled?: boolean
}

/**
 * Hook to handle keyboard shortcuts for workflow canvas operations.
 * Handles copy, paste, duplicate, undo, and redo shortcuts.
 *
 * @example
 * ```tsx
 * useKeyboardShortcuts({
 *   nodesRef,
 *   onCopy: handleCopyNodes,
 *   onPaste: handlePasteNodes,
 *   onUndo: handleUndo,
 *   onRedo: handleRedo,
 *   disabled: isViewOnly,
 * })
 * ```
 */
export function useKeyboardShortcuts({
  nodesRef,
  onCopy,
  onPaste,
  onUndo,
  onRedo,
  disabled = false,
}: UseKeyboardShortcutsOptions): void {
  // Store callbacks in refs to avoid re-registering event listener
  const callbacksRef = useRef({ onCopy, onPaste, onUndo, onRedo })
  callbacksRef.current = { onCopy, onPaste, onUndo, onRedo }

  useEffect(() => {
    if (disabled) return

    const handleKeyDown = (event: KeyboardEvent) => {
      // Early return: All shortcuts require Ctrl/Cmd modifier
      if (!event.ctrlKey && !event.metaKey) {
        return
      }

      // Check if user is typing in an input field
      const target = event.target as HTMLElement
      if (
        target.tagName === 'INPUT' ||
        target.tagName === 'TEXTAREA' ||
        target.isContentEditable
      ) {
        return
      }

      // Allow native copy when text is selected (e.g., in chat messages)
      if (event.key === 'c') {
        const selection = window.getSelection()
        if (selection && selection.toString().length > 0) {
          // Let browser handle native text copy
          return
        }
      }

      const { onCopy, onPaste, onUndo, onRedo } = callbacksRef.current

      // Handle shortcuts - use switch for cleaner control flow
      switch (event.key) {
        case 'c':
          event.preventDefault()
          onCopy()
          break

        case 'v':
          event.preventDefault()
          onPaste()
          break

        case 'd':
          event.preventDefault()
          // Use nodesRef to avoid dependency on nodes array
          const selectedNodes = nodesRef.current.filter(
            (node) => node.selected && node.id !== '__start__'
          )
          if (selectedNodes.length > 0) {
            onCopy()
            // Small delay to ensure clipboard is set
            setTimeout(onPaste, 0)
          }
          break

        case 'z':
          event.preventDefault()
          if (event.shiftKey) {
            onRedo() // Ctrl+Shift+Z or Cmd+Shift+Z for redo
          } else {
            onUndo() // Ctrl+Z or Cmd+Z for undo
          }
          break

        case 'y':
          event.preventDefault()
          onRedo() // Ctrl+Y or Cmd+Y for redo (Windows style)
          break
      }
    }

    window.addEventListener('keydown', handleKeyDown)
    return () => window.removeEventListener('keydown', handleKeyDown)
  }, [disabled, nodesRef])
}
