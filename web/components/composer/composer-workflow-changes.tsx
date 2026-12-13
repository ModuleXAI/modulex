'use client'

import { memo, useState } from 'react'
import { Plus, Pencil, Trash2, Link2 } from 'lucide-react'
import { cn } from '@/lib/utils'
import type { WorkflowChangeBlock } from '@/lib/types/composer'

interface ComposerWorkflowChangesProps {
  changes: WorkflowChangeBlock
}

// Parse string change to extract action type and details
function parseChangeString(change: string): { icon: 'add' | 'modify' | 'delete' | 'edge'; label: string } {
  const lowerChange = change.toLowerCase()

  if (lowerChange.startsWith('added node') || lowerChange.startsWith('add node')) {
    return { icon: 'add', label: change }
  }
  if (lowerChange.startsWith('added edge') || lowerChange.startsWith('add edge')) {
    return { icon: 'edge', label: change }
  }
  if (lowerChange.startsWith('modified') || lowerChange.startsWith('updated') || lowerChange.startsWith('modify')) {
    return { icon: 'modify', label: change }
  }
  if (lowerChange.startsWith('removed') || lowerChange.startsWith('deleted') || lowerChange.startsWith('delete')) {
    return { icon: 'delete', label: change }
  }

  return { icon: 'edge', label: change }
}

export const ComposerWorkflowChanges = memo(function ComposerWorkflowChanges({
  changes,
}: ComposerWorkflowChangesProps) {
  const [isExpanded, setIsExpanded] = useState(false)

  if (!changes.changes_made || changes.changes_made.length === 0) return null

  const getActionIcon = (iconType: 'add' | 'modify' | 'delete' | 'edge') => {
    switch (iconType) {
      case 'add':
        return <Plus size={14} strokeWidth={1.5} className="text-(--status-success-1)" />
      case 'modify':
        return <Pencil size={14} strokeWidth={1.5} className="text-(--status-info-1)" />
      case 'delete':
        return <Trash2 size={14} strokeWidth={1.5} className="text-(--status-danger-1)" />
      case 'edge':
      default:
        return <Link2 size={14} strokeWidth={1.5} className="text-muted-foreground" />
    }
  }

  return (
    <div className="mt-0.5">
      <button
        type="button"
        aria-expanded={isExpanded}
        className="group flex items-center gap-1 text-xs text-muted-foreground hover:text-foreground transition-colors"
        onClick={() => setIsExpanded(!isExpanded)}
      >
        <span
          aria-hidden="true"
          className={cn(
            'inline-block transition-transform',
            isExpanded && 'rotate-90'
          )}
        >
          ›
        </span>
        <span>
          {changes.changes_made.length} change{changes.changes_made.length !== 1 ? 's' : ''} applied
        </span>
      </button>

      {isExpanded && (
        <div className="ml-3 pl-2 border-l border-fill-2 mt-0.5 space-y-px">
          {changes.changes_made.map((change, index) => {
            const isString = typeof change === 'string'
            const parsed = isString
              ? parseChangeString(change)
              : { icon: 'edge' as const, label: String(change) }

            return (
              <div
                key={index}
                className="flex items-center gap-1 text-xs text-muted-foreground"
              >
                {getActionIcon(parsed.icon)}
                <span>{parsed.label}</span>
              </div>
            )
          })}
        </div>
      )}
    </div>
  )
})

export default ComposerWorkflowChanges
