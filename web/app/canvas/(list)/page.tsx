'use client'

import { useEffect, useState, useCallback } from 'react'
import { useRouter } from 'next/navigation'
import { IconLogo } from '@/components/ui/icons'
import { useWorkflowSyncStore } from '@/stores/workflow-sync-store'
import { socketClient, EMIT_EVENTS, LISTEN_EVENTS, type WorkflowCreatedEvent } from '@/lib/websocket'
import { HeadBar } from '@/components/shell/head-bar'
import { Button } from '@/components/ui/button'
import { Plus, Workflow } from 'lucide-react'
import { toast } from 'sonner'
import { markComposerStartFresh } from '@/lib/composer/start-fresh'
import { canvasWorkflowPath } from '@/lib/routes'

export default function WorkflowBuilderPage() {
  const router = useRouter()
  const [isCreating, setIsCreating] = useState(false)

  const workflowList = useWorkflowSyncStore((state) => state.workflowList)
  const workflowListLoaded = useWorkflowSyncStore((state) => state.workflowListLoaded)
  const workflowListProvisional = useWorkflowSyncStore((state) => state.workflowListProvisional)
  // A REST seed paints the sidebar instantly, but committing to an id must
  // wait for the socket's authoritative list — a stale snapshot could
  // redirect into a workflow another user deleted (dead-end 404 screen).
  const listAuthoritative = workflowListLoaded && !workflowListProvisional

  // Redirect to most recent workflow once the authoritative list loads
  useEffect(() => {
    if (!listAuthoritative || workflowList.length === 0) return

    const sorted = [...workflowList].sort(
      (a, b) => new Date(b.updated_at).getTime() - new Date(a.updated_at).getTime()
    )
    router.replace(canvasWorkflowPath(sorted[0].id))
  }, [listAuthoritative, workflowList, router])

  const handleCreate = useCallback(async () => {
    if (isCreating) return
    setIsCreating(true)

    try {
      const socket = socketClient.getSocket()
      if (!socket?.connected) {
        toast.error('Not connected. Please wait a moment and try again.')
        return
      }

      const result = await new Promise<WorkflowCreatedEvent | null>((resolve) => {
        const onCreated = (data: WorkflowCreatedEvent) => {
          socket.off(LISTEN_EVENTS.WORKFLOW_CREATED, onCreated)
          resolve(data)
        }
        socket.on(LISTEN_EVENTS.WORKFLOW_CREATED, onCreated)
        socket.emit(EMIT_EVENTS.WORKFLOW_CREATE, { type: 'workflow:create', payload: {} })

        setTimeout(() => {
          socket.off(LISTEN_EVENTS.WORKFLOW_CREATED, onCreated)
          resolve(null)
        }, 10000)
      })

      if (result?.workflowId) {
        // Explicitly request updated list so sidebar reflects the new workflow
        socket.emit(EMIT_EVENTS.REQUEST_WORKFLOWS_LIST)
        // Open the composer on a fresh chat for this brand-new workflow.
        markComposerStartFresh(result.workflowId)
        router.push(canvasWorkflowPath(result.workflowId))
      } else {
        toast.error('Failed to create workflow. Please try again.')
      }
    } catch {
      toast.error('Failed to create workflow. Please try again.')
    } finally {
      setIsCreating(false)
    }
  }, [isCreating, router])

  // Loading while we wait for the authoritative workflow list — or while it
  // has loaded with workflows and the effect above is about to redirect to the
  // most recent one. Without the length guard the empty state paints for one
  // frame (effects run after paint) before the redirect fires, flashing
  // "Create your first workflow". A provisional (seeded) list also keeps the
  // loader: it must neither redirect nor claim emptiness.
  if (!listAuthoritative || workflowList.length > 0) {
    return (
      <div className="h-full w-full flex items-center justify-center bg-background">
        <div className="relative">
          <IconLogo className="h-12 w-12 animate-pulse" />
          <div className="absolute inset-0 animate-ping opacity-20">
            <IconLogo className="h-12 w-12" />
          </div>
        </div>
      </div>
    )
  }

  // No workflows — empty state
  return (
    <>
      <HeadBar label="Canvas" />
      <div className="min-h-0 w-full flex-1 flex items-center justify-center">
      <div className="flex flex-col items-center gap-6 text-center max-w-sm px-6">
        <div className="rounded-xl border border-fill-2 bg-fill-3 p-5">
          <Workflow size={16} strokeWidth={1.5} className="text-muted-foreground" />
        </div>
        <div className="space-y-2">
          <h2 className="text-lg font-semibold">No workflows yet</h2>
          <p className="text-sm text-muted-foreground leading-relaxed">
            Create your first workflow to start automating tasks with AI.
          </p>
        </div>
        <Button type="button" onClick={handleCreate} disabled={isCreating} aria-busy={isCreating} className="gap-2">
          <Plus size={16} strokeWidth={1.5} aria-hidden="true" />
          {isCreating ? 'Creating…' : 'Create your first workflow'}
        </Button>
      </div>
      </div>
    </>
  )
}
