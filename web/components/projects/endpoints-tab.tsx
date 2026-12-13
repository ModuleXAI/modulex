// Modified for the self-hosted version of ModuleX.
'use client'

import * as React from 'react'
import { Bot, MoreHorizontal, Pencil, Plus, Trash2, Workflow } from 'lucide-react'
import { toast } from 'sonner'

import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from '@/components/ui/alert-dialog'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu'
import { EmptyState } from '@/components/ui/empty-state'
import { QueryErrorState } from '@/components/ui/query-error-state'
import { Skeleton } from '@/components/ui/skeleton'
import { Switch } from '@/components/ui/switch'
import { CopyButton } from '@/components/projects/copy-button'
import { EndpointDialog } from '@/components/projects/endpoint-dialog'
import { useDeleteEndpoint, useProjectEndpoints, useUpdateEndpoint } from '@/hooks/use-projects'
import { callExample, endpointUrl } from '@/lib/projects/status'
import { cn } from '@/lib/utils'
import type { ProjectDetail, ProjectEndpoint } from '@/types/projects'

/** One line describing what the endpoint is bound to, per the brief's list spec. */
function bindingSummary(endpoint: ProjectEndpoint): string {
  if (endpoint.kind === 'assistant') {
    const kbCount = endpoint.assistant_config?.knowledge_base_ids?.length ?? 0
    return kbCount > 0
      ? `Assistant · ${kbCount} knowledge ${kbCount === 1 ? 'base' : 'bases'}`
      : 'Assistant'
  }
  return endpoint.binding_mode === 'pinned'
    ? 'Workflow · pinned deployment'
    : 'Workflow · live deployment'
}

export function EndpointsTab({ project }: { project: ProjectDetail }) {
  const endpointsQuery = useProjectEndpoints(project.id)
  const updateEndpoint = useUpdateEndpoint(project.id)
  const deleteEndpoint = useDeleteEndpoint(project.id)

  const [dialogOpen, setDialogOpen] = React.useState(false)
  const [editing, setEditing] = React.useState<ProjectEndpoint | null>(null)
  const [pendingDelete, setPendingDelete] = React.useState<ProjectEndpoint | null>(null)

  const endpoints = endpointsQuery.data ?? []

  const openCreate = () => {
    setEditing(null)
    setDialogOpen(true)
  }

  const openEdit = (endpoint: ProjectEndpoint) => {
    setEditing(endpoint)
    setDialogOpen(true)
  }

  const toggleEnabled = async (endpoint: ProjectEndpoint, isEnabled: boolean) => {
    try {
      await updateEndpoint.mutateAsync({ endpointId: endpoint.id, input: { is_enabled: isEnabled } })
      toast.success(isEnabled ? 'Endpoint enabled' : 'Endpoint disabled')
    } catch (error) {
      toast.error('Failed to update endpoint', {
        description: error instanceof Error ? error.message : undefined,
      })
    }
  }

  const confirmDelete = async () => {
    if (!pendingDelete) return
    try {
      await deleteEndpoint.mutateAsync(pendingDelete.id)
      toast.success('Endpoint deleted')
    } catch (error) {
      toast.error('Failed to delete endpoint', {
        description: error instanceof Error ? error.message : undefined,
      })
    } finally {
      setPendingDelete(null)
    }
  }

  return (
    <div className="space-y-4">
      <div className="flex items-center justify-between gap-2">
        <p className="text-xs text-(--text-secondary)">
          {project.base_url
            ? 'Each endpoint gives your app a path to one workflow or assistant.'
            : 'Set up an address in Settings & Domain before calling these endpoints.'}
        </p>
        <Button size="sm" onClick={openCreate}>
          <Plus size={14} strokeWidth={2} aria-hidden="true" />
          New endpoint
        </Button>
      </div>

      {endpointsQuery.error ? (
        <QueryErrorState
          description={(endpointsQuery.error as Error).message}
          onRetry={() => {
            void endpointsQuery.refetch()
          }}
        />
      ) : endpointsQuery.isLoading ? (
        <div className="space-y-2">
          {[...Array(3)].map((_, index) => (
            <Skeleton key={index} className="h-16 rounded-xl" />
          ))}
        </div>
      ) : endpoints.length === 0 ? (
        <EmptyState
          icon={Workflow}
          title="No endpoints yet"
          description="Choose a deployed workflow or configure an assistant for your app."
          action={
            <Button size="sm" onClick={openCreate}>
              <Plus size={14} strokeWidth={2} aria-hidden="true" />
              New endpoint
            </Button>
          }
        />
      ) : (
        <ul className="divide-y divide-fill-2 overflow-hidden rounded-xl border border-fill-2 bg-card">
          {endpoints.map(endpoint => {
            const url = endpointUrl(project, endpoint)
            const Icon = endpoint.kind === 'assistant' ? Bot : Workflow
            return (
              <li key={endpoint.id} className="flex items-center gap-3 px-4 py-3">
                <Icon
                  size={16}
                  strokeWidth={1.5}
                  aria-hidden="true"
                  className={cn('shrink-0 text-(--text-secondary)', !endpoint.is_enabled && 'text-(--text-tier-3)')}
                />

                <div className="min-w-0 flex-1 space-y-0.5">
                  <div className="flex items-center gap-2">
                    <span
                      className={cn(
                        'truncate font-mono text-sm',
                        endpoint.is_enabled ? 'text-(--text-primary)' : 'text-(--text-tier-3)'
                      )}
                    >
                      {endpoint.path}
                    </span>
                    {!endpoint.is_enabled && <Badge>Disabled</Badge>}
                  </div>
                  <p className="truncate text-xs text-(--text-secondary)">
                    {bindingSummary(endpoint)} · {endpoint.timeout_seconds}s timeout
                  </p>
                </div>

                <CopyButton
                  value={callExample(project, endpoint)}
                  label={`call example for ${endpoint.name}`}
                  disabled={!url}
                />

                <Switch
                  checked={endpoint.is_enabled}
                  onCheckedChange={checked => toggleEnabled(endpoint, checked)}
                  aria-label={`${endpoint.is_enabled ? 'Disable' : 'Enable'} ${endpoint.name}`}
                />

                <DropdownMenu>
                  <DropdownMenuTrigger asChild>
                    <Button variant="ghost" size="sm" aria-label={`Actions for ${endpoint.name}`}>
                      <MoreHorizontal size={14} strokeWidth={1.5} aria-hidden="true" />
                    </Button>
                  </DropdownMenuTrigger>
                  <DropdownMenuContent align="end">
                    <DropdownMenuItem onClick={() => openEdit(endpoint)}>
                      <Pencil size={14} strokeWidth={1.5} aria-hidden="true" />
                      Edit
                    </DropdownMenuItem>
                    <DropdownMenuItem
                      className="text-destructive"
                      onClick={() => setPendingDelete(endpoint)}
                    >
                      <Trash2 size={14} strokeWidth={1.5} aria-hidden="true" />
                      Delete
                    </DropdownMenuItem>
                  </DropdownMenuContent>
                </DropdownMenu>
              </li>
            )
          })}
        </ul>
      )}

      <EndpointDialog
        projectId={project.id}
        endpoint={editing}
        open={dialogOpen}
        onOpenChange={setDialogOpen}
      />

      <AlertDialog open={!!pendingDelete} onOpenChange={open => !open && setPendingDelete(null)}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>Delete endpoint?</AlertDialogTitle>
            <AlertDialogDescription>
              <span className="font-mono">{pendingDelete?.path}</span> stops answering immediately.
              Calls to it will fail.
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>Cancel</AlertDialogCancel>
            <AlertDialogAction
              className="bg-destructive text-on-accent hover:bg-destructive/90"
              onClick={confirmDelete}
            >
              Delete
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </div>
  )
}
