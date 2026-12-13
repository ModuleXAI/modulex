'use client'

import { memo, useCallback } from 'react'
import { Button } from '@/components/ui/button'
import { Save, Undo2, Loader2, AlertTriangle } from 'lucide-react'
import { cn } from '@/lib/utils'
import { useComposerStore } from '@/stores/composer-store'
import { toast } from 'sonner'
import type { WorkflowSchema } from '@/lib/api/workflows'

interface ComposerActionsProps {
  onWorkflowRefresh?: () => void
  onSchemaUpdate?: (schema: WorkflowSchema) => void
}

export const ComposerActions = memo(function ComposerActions({
  onWorkflowRefresh,
  onSchemaUpdate,
}: ComposerActionsProps) {
  const hasPendingChanges = useComposerStore((s) => s.hasPendingChanges)
  const pendingChanges = useComposerStore((s) => s.pendingChanges)
  const isSaving = useComposerStore((s) => s.isSaving)
  const isReverting = useComposerStore((s) => s.isReverting)
  const saveChanges = useComposerStore((s) => s.saveChanges)
  const revertChanges = useComposerStore((s) => s.revertChanges)

  const handleSave = useCallback(async () => {
    try {
      await saveChanges((schema) => {
        onSchemaUpdate?.(schema)
        onWorkflowRefresh?.()
      })
    } catch (err) {
      toast.error(err instanceof Error ? err.message : 'Failed to save changes')
    }
  }, [saveChanges, onSchemaUpdate, onWorkflowRefresh])

  const handleRevert = useCallback(async () => {
    try {
      await revertChanges((schema) => {
        onSchemaUpdate?.(schema)
        onWorkflowRefresh?.()
      })
    } catch (err) {
      toast.error(err instanceof Error ? err.message : 'Failed to revert changes')
    }
  }, [revertChanges, onSchemaUpdate, onWorkflowRefresh])

  if (!hasPendingChanges) return null

  return (
    <div className="flex items-center justify-between gap-2">
      <div className="flex items-center gap-1 text-xs text-(--composer-badge-pending-fg)">
        <AlertTriangle size={14} strokeWidth={1.5} aria-hidden="true" />
        <span>
          <span className="tabular-nums">{pendingChanges.length}</span> unsaved change{pendingChanges.length !== 1 ? 's' : ''}
        </span>
      </div>

      <div className="flex items-center gap-1.5">
        <Button
          type="button"
          variant="outline"
          size="sm"
          className="h-6 text-xs px-2 gap-1 [&_svg]:size-3.5"
          onClick={handleRevert}
          disabled={isSaving || isReverting}
          aria-busy={isReverting}
        >
          {isReverting ? (
            <Loader2 strokeWidth={1.5} className="motion-safe:animate-spin" aria-hidden="true" />
          ) : (
            <Undo2 strokeWidth={1.5} aria-hidden="true" />
          )}
          Revert
        </Button>

        <Button
          type="button"
          variant="outline"
          size="sm"
          className="h-6 text-xs px-2 gap-1 [&_svg]:size-3.5"
          onClick={handleSave}
          disabled={isSaving || isReverting}
          aria-busy={isSaving}
        >
          {isSaving ? (
            <Loader2 strokeWidth={1.5} className="motion-safe:animate-spin" aria-hidden="true" />
          ) : (
            <Save strokeWidth={1.5} aria-hidden="true" />
          )}
          Save
        </Button>
      </div>
    </div>
  )
})

export default ComposerActions
