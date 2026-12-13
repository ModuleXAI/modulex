'use client'

import { McpInlineConfirmation } from '@/components/mcp/mcp-inline-confirmation'
import { McpWorkflowSelector } from '@/components/mcp/mcp-workflow-selector'
import { Button } from '@/components/ui/button'
import { QueryErrorState } from '@/components/ui/query-error-state'
import { Skeleton } from '@/components/ui/skeleton'
import { Switch } from '@/components/ui/switch'
import {
  useMcpBuiltinToolMutation,
  useMcpBuiltinToolsQuery,
  useAttachMcpWorkflowMutation,
  useReconcileMcpWorkflowToolsMutation,
  useMcpWorkflowToolMutation,
  useMcpWorkflowToolsQuery,
} from '@/hooks/use-mcp-publishing-query'
import { coalesceBuiltinTools, getMcpWorkflowToolViewStatus } from '@/lib/mcp/status'
import { mcpPublishingErrorMessage } from '@/lib/mcp/error-messages'
import { statusBadgeClass } from '@/lib/status-styles'
import { cn } from '@/lib/utils'
import {
  MCP_BUILTIN_TOOL_NAMES,
  McpApiError,
  type McpBuiltinToolName,
  type CreateMcpWorkflowToolInput,
  type McpServer,
  type McpWorkflowTool,
} from '@/types/mcp-publishing'
import { Archive, ChevronDown, Code2, Plus, RefreshCw, RotateCcw, Trash2, Wrench } from 'lucide-react'
import { useState } from 'react'

interface McpServerToolsProps {
  organizationId: string
  server: McpServer
  enabled: boolean
  canManage: boolean
}

type ToolConfirmation =
  | { type: 'disable-builtin'; toolName: McpBuiltinToolName }
  | { type: 'archive-workflow'; tool: McpWorkflowTool }
  | { type: 'delete-workflow'; tool: McpWorkflowTool }

function builtInLabel(name: McpBuiltinToolName) {
  return name.split('_').map(part => part.charAt(0).toUpperCase() + part.slice(1)).join(' ')
}

function inputFieldCount(tool: McpWorkflowTool) {
  const properties = tool.input_schema?.properties
  return properties && typeof properties === 'object' && !Array.isArray(properties)
    ? Object.keys(properties).length
    : 0
}

function toolErrorMessage(error: unknown) {
  if (!(error instanceof McpApiError)) return 'The tool change failed. Try again.'
  if (error.code === 'WORKFLOW_NOT_DEPLOYED') return 'Deploy the workflow before synchronizing this tool.'
  if (error.code === 'DEPLOYMENT_INCONSISTENT') return 'The active deployment is unavailable. Try again after the workflow is repaired.'
  if (error.code === 'TOOL_CONFLICT') return 'Another published tool already uses this external name.'
  if (error.code === 'TOOL_SYNC_REQUIRED') return 'Synchronize this tool before restoring it.'
  return mcpPublishingErrorMessage(error)
}

export function McpServerTools({
  organizationId,
  server,
  enabled,
  canManage,
}: McpServerToolsProps) {
  const serverId = server.id
  const workflows = useMcpWorkflowToolsQuery({ organizationId, serverId, enabled, canManage, includeArchived: true })
  const builtins = useMcpBuiltinToolsQuery({ organizationId, serverId, enabled, canManage })
  const workflowMutation = useMcpWorkflowToolMutation(organizationId, serverId)
  const attachMutation = useAttachMcpWorkflowMutation(organizationId, serverId)
  const builtinMutation = useMcpBuiltinToolMutation(organizationId, serverId)
  const reconcile = useReconcileMcpWorkflowToolsMutation(
    organizationId,
    serverId,
    server.version
  )
  const [schemaTool, setSchemaTool] = useState<McpWorkflowTool | null>(null)
  const [attachSelection, setAttachSelection] = useState<
    CreateMcpWorkflowToolInput[]
  >([])
  const [confirmation, setConfirmation] = useState<ToolConfirmation | null>(null)
  const [mutationError, setMutationError] = useState<string | null>(null)
  const [announcement, setAnnouncement] = useState('')

  if (workflows.isLoading || builtins.isLoading) {
    return <div role="status" aria-label="Loading MCP tools" className="space-y-2">{[0, 1, 2].map(index => <Skeleton key={index} className="h-20 w-full" />)}</div>
  }

  if (workflows.error || builtins.error) {
    const error = workflows.error ?? builtins.error
    return <QueryErrorState title="Could not load MCP tools" description={error instanceof Error ? error.message : null} onRetry={() => Promise.all([workflows.refetch(), builtins.refetch()]).then(() => undefined)} />
  }

  const currentBuiltins = coalesceBuiltinTools(builtins.data?.tools ?? [])
  const builtinState = new Map(currentBuiltins.map(tool => [tool.tool_name, tool.enabled]))
  const workflowTools = workflows.data?.tools ?? []
  const enabledBuiltins = MCP_BUILTIN_TOOL_NAMES.filter(name => builtinState.get(name)).length
  const activeWorkflows = workflowTools.filter(
    tool => !tool.archived_at && tool.sync_status === 'current'
  ).length
  const actionsDisabled = server.status !== 'active'
  const scopeManaged = server.workflow_scope === 'all_deployed'
  const scopeIssues =
    workflows.data?.scope_issues ?? server.workflow_scope_issues

  const runWorkflowAction = async (
    action: 'synchronize' | 'archive' | 'restore' | 'delete',
    toolId: string
  ) => {
    setMutationError(null)
    try {
      await workflowMutation.mutateAsync({ action, toolId })
      setAnnouncement(action === 'synchronize' ? 'Tool synchronized' : `Tool ${action}d`)
      return true
    } catch (error) {
      setMutationError(toolErrorMessage(error))
      return false
    }
  }

  const runConfirmation = async () => {
    if (!confirmation) return
    try {
      if (confirmation.type === 'disable-builtin') {
        await builtinMutation.mutateAsync({ toolName: confirmation.toolName, enabled: false })
      } else {
        const succeeded = await runWorkflowAction(
          confirmation.type === 'archive-workflow' ? 'archive' : 'delete',
          confirmation.tool.id
        )
        if (!succeeded) return
      }
      setConfirmation(null)
    } catch (error) {
      if (confirmation.type === 'disable-builtin') setMutationError(toolErrorMessage(error))
    }
  }

  const attachSelectedWorkflow = async () => {
    const selected = attachSelection[0]
    if (!selected) return
    setMutationError(null)
    try {
      await attachMutation.mutateAsync(selected)
      setAttachSelection([])
      setAnnouncement('Workflow attached')
    } catch (error) {
      if (
        error instanceof McpApiError &&
        error.code === 'TOOL_CONFLICT'
      ) {
        setAttachSelection([])
      }
      setMutationError(toolErrorMessage(error))
    }
  }

  const confirmationContent = confirmation?.type === 'disable-builtin'
    ? {
        title: `Disable ${builtInLabel(confirmation.toolName)}?`,
        description: 'This tool immediately disappears from external discovery and calls for every server key.',
        label: 'Disable tool',
      }
    : confirmation?.type === 'archive-workflow'
      ? {
          title: `Archive ${confirmation.tool.external_name}?`,
          description: 'Archiving makes this tool undiscoverable and unavailable to connected clients. You can restore it later.',
          label: 'Archive tool',
        }
      : confirmation?.type === 'delete-workflow'
        ? {
            title: `Delete ${confirmation.tool.external_name}?`,
            description: 'This permanently removes the published tool identity. The underlying workflow is not deleted.',
            label: 'Delete tool',
          }
        : null

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div><h3 className="text-sm font-medium">Published tools</h3><p className="mt-1 text-xs text-(--text-secondary)">{enabledBuiltins} built-in · {activeWorkflows} workflow tools active</p></div>
        <div className="max-w-xs text-right">
          <Button
            variant="outline"
            size="sm"
            disabled={actionsDisabled || reconcile.isPending}
            onClick={() => {
              setMutationError(null)
              reconcile.mutate(undefined, {
                onSuccess: () => setAnnouncement('Workflow tools reconciled'),
                onError: error => setMutationError(toolErrorMessage(error)),
              })
            }}
          >
            <RefreshCw size={14} strokeWidth={1.5} aria-hidden />
            {reconcile.isPending ? 'Reconciling…' : 'Reconcile workflow tools'}
          </Button>
          <p className="mt-1 text-2xs leading-4 text-(--text-secondary)">
            Reconcile updates tools to match the saved scope. It does not run any workflow.
          </p>
        </div>
      </div>
      {actionsDisabled ? <div className="rounded-lg border border-(--status-warning-br) bg-(--status-warning-0) p-3 text-xs text-(--text-secondary)">Reactivate this server before changing its published tools.</div> : null}
      {scopeManaged ? (
        <div className="rounded-lg border border-fill-2 bg-card p-3 text-xs text-(--text-secondary)">
          Workflow membership is managed automatically for this all-deployed server. To add or remove workflows individually, create a new server with Selected workflows.
        </div>
      ) : null}
      {scopeIssues.length > 0 ? (
        <div
          role="status"
          className="rounded-lg border border-(--status-warning-br) bg-(--status-warning-0) p-3"
        >
          <p className="text-xs font-medium">
            Some workflows could not be published
          </p>
          <ul className="mt-1 space-y-1 text-xs text-(--text-secondary)">
            {scopeIssues.map(issue => (
              <li key={`${issue.code}-${issue.workflow_id}`}>
                {issue.workflow_name}: <code>{issue.code}</code>
              </li>
            ))}
          </ul>
        </div>
      ) : null}
      {mutationError ? <div role="alert" className="rounded-lg border border-(--status-danger-br) bg-(--status-danger-0) p-3 text-xs text-(--status-danger-1)">{mutationError}</div> : null}
      <p aria-live="polite" className="sr-only">{announcement}</p>

      <section className="space-y-2">
        <div><h4 className="text-xs font-medium">Built-in tools</h4><p className="mt-0.5 text-[11px] text-(--text-tier-3)">Changes apply to every active key for this server.</p></div>
        <div className="divide-y divide-fill-2 rounded-lg border border-fill-2 bg-card">
          {MCP_BUILTIN_TOOL_NAMES.map(name => {
            const checked = builtinState.get(name) ?? false
            return (
              <div key={name} className="flex items-center gap-3 px-3 py-2.5">
                <span className="flex size-7 shrink-0 items-center justify-center rounded-md bg-fill-2"><Wrench size={14} strokeWidth={1.5} aria-hidden /></span>
                <span className="min-w-0 flex-1"><span className="block text-xs font-medium">{builtInLabel(name)}</span><code className="block truncate text-[11px] text-(--text-tier-3)">{name}</code></span>
                <Switch
                  checked={checked}
                  disabled={actionsDisabled || builtinMutation.isPending}
                  onCheckedChange={next => {
                    setMutationError(null)
                    if (!next) {
                      setConfirmation({ type: 'disable-builtin', toolName: name })
                      return
                    }
                    builtinMutation.mutate(
                      { toolName: name, enabled: true },
                      { onError: error => setMutationError(toolErrorMessage(error)) }
                    )
                  }}
                  aria-label={`${checked ? 'Disable' : 'Enable'} ${builtInLabel(name)}`}
                />
              </div>
            )
          })}
        </div>
      </section>

      <section className="space-y-2">
        <div><h4 className="text-xs font-medium">Workflow tools</h4><p className="mt-0.5 text-[11px] text-(--text-tier-3)">Synchronizing republishes metadata from the current immutable deployment. It does not execute the workflow.</p></div>
        {!scopeManaged ? (
          <div className="rounded-lg border border-fill-2 bg-card p-3">
            <McpWorkflowSelector
              organizationId={organizationId}
              enabled={enabled && canManage}
              value={attachSelection}
              onChange={setAttachSelection}
              disabled={actionsDisabled || attachMutation.isPending}
              excludedWorkflowIds={workflowTools.map(tool => tool.workflow_id)}
              maxSelections={1}
            />
            <div className="mt-2 flex justify-end">
              <Button
                type="button"
                size="sm"
                disabled={
                  actionsDisabled ||
                  attachMutation.isPending ||
                  attachSelection.length === 0
                }
                onClick={attachSelectedWorkflow}
              >
                <Plus size={14} strokeWidth={2} aria-hidden />
                {attachMutation.isPending ? 'Attaching…' : 'Attach workflow'}
              </Button>
            </div>
          </div>
        ) : null}
        {workflowTools.length === 0 ? (
          <div className="rounded-lg border border-dashed border-fill-2 p-4 text-center text-xs text-(--text-secondary)">
            {scopeManaged
              ? 'No workflow tools are currently materialized.'
              : 'No workflow tools are attached.'}
          </div>
        ) : (
          <div className="space-y-2">
            {workflowTools.map(tool => {
              const status = getMcpWorkflowToolViewStatus(tool)
              return (
                <article key={tool.id} className="rounded-lg border border-fill-2 bg-card p-3">
                  <div className="flex items-start gap-3">
                    <span className="min-w-0 flex-1">
                      <span className="flex flex-wrap items-center gap-2"><code className="text-xs font-medium text-(--text-primary)">{tool.external_name}</code><span className={cn('rounded-full px-1.5 py-0.5 text-2xs font-medium', statusBadgeClass[status.kind])}>{status.label}</span></span>
                      <span className="mt-1 block text-xs text-(--text-primary)">
                        {tool.workflow_name ?? 'Unknown workflow'}
                        {tool.managed_by_scope ? (
                          <span className="ml-2 rounded-full bg-fill-2 px-1.5 py-0.5 text-2xs font-medium">
                            Scope managed
                          </span>
                        ) : null}
                      </span>
                      {tool.description ? <span className="mt-1 block text-[11px] text-(--text-secondary)">{tool.description}</span> : null}
                      <span className="mt-1 block font-mono text-[11px] text-(--text-tier-3)">Live version {tool.source_deployment_version ?? 'unknown'} · {inputFieldCount(tool)} input fields · Timeout {tool.timeout_seconds}s</span>
                      {tool.sync_error_code ? (
                        <span className="mt-0.5 block font-mono text-[11px] text-(--status-danger-1)">
                          {tool.sync_error_code}
                        </span>
                      ) : null}
                      <span className="mt-0.5 block font-mono text-[11px] text-(--text-tier-3)">Updated {new Intl.DateTimeFormat(undefined, { dateStyle: 'medium', timeStyle: 'short' }).format(new Date(tool.updated_at))}</span>
                    </span>
                  </div>
                  <div className="mt-3 flex flex-wrap gap-2">
                    {tool.sync_status !== 'current' ? <Button variant="outline" size="sm" disabled={actionsDisabled || workflowMutation.isPending} onClick={() => runWorkflowAction('synchronize', tool.id)}><RefreshCw size={14} strokeWidth={1.5} aria-hidden />Synchronize</Button> : null}
                    {!scopeManaged ? (
                      !tool.archived_at ? <Button variant="outline" size="sm" disabled={actionsDisabled || workflowMutation.isPending} onClick={() => setConfirmation({ type: 'archive-workflow', tool })}><Archive size={14} strokeWidth={1.5} aria-hidden />Archive</Button> : <Button variant="outline" size="sm" disabled={actionsDisabled || workflowMutation.isPending} onClick={() => runWorkflowAction('restore', tool.id)}><RotateCcw size={14} strokeWidth={1.5} aria-hidden />Restore</Button>
                    ) : null}
                    {tool.input_schema ? <Button variant="ghost" size="sm" onClick={() => setSchemaTool(schemaTool?.id === tool.id ? null : tool)}><Code2 size={14} strokeWidth={1.5} aria-hidden />View input schema<ChevronDown size={12} strokeWidth={1.5} className={cn('transition-transform', schemaTool?.id === tool.id && 'rotate-180')} aria-hidden /></Button> : null}
                    {!scopeManaged ? <Button variant="ghost" size="sm" className="text-destructive" disabled={actionsDisabled || workflowMutation.isPending} onClick={() => setConfirmation({ type: 'delete-workflow', tool })}><Trash2 size={14} strokeWidth={1.5} aria-hidden />Delete</Button> : null}
                  </div>
                  {schemaTool?.id === tool.id ? <pre className="mt-3 max-h-64 overflow-auto rounded-md bg-fill-2 p-3 text-[11px]"><code>{JSON.stringify(tool.input_schema, null, 2)}</code></pre> : null}
                </article>
              )
            })}
          </div>
        )}
      </section>

      {confirmationContent ? (
        <McpInlineConfirmation
          title={confirmationContent.title}
          description={confirmationContent.description}
          confirmLabel={confirmationContent.label}
          destructive={confirmation?.type === 'delete-workflow'}
          pending={workflowMutation.isPending || builtinMutation.isPending}
          onCancel={() => setConfirmation(null)}
          onConfirm={runConfirmation}
        />
      ) : null}
    </div>
  )
}
