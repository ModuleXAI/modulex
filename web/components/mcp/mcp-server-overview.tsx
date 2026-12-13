'use client'

import { McpInlineConfirmation } from '@/components/mcp/mcp-inline-confirmation'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { Textarea } from '@/components/ui/textarea'
import {
  useMcpServerLifecycleMutation,
  useUpdateMcpServerMutation,
} from '@/hooks/use-mcp-publishing-query'
import { statusBadgeClass } from '@/lib/status-styles'
import { cn } from '@/lib/utils'
import { validateServerBasics } from '@/lib/mcp/validation'
import type { McpServer, McpWorkflowScope } from '@/types/mcp-publishing'
import { McpApiError } from '@/types/mcp-publishing'
import { AlertCircle, Check, Copy, RotateCcw, Save, ShieldOff, Trash2 } from 'lucide-react'
import { useState } from 'react'

interface McpServerOverviewProps {
  organizationId: string
  server: McpServer
  activeKeyCount: number | null
  enabledToolCount: number | null
  attentionToolCount: number | null
  onDeleted: (serverName: string) => void
  onReactivate: () => void
}

type LifecycleAction = 'revoke' | 'reactivate' | 'delete'

function workflowScopeLabel(scope: McpWorkflowScope): string {
  return scope === 'all_deployed'
    ? 'All deployed workflows'
    : 'Selected workflows'
}

export function McpServerOverview({
  organizationId,
  server,
  activeKeyCount,
  enabledToolCount,
  attentionToolCount,
  onDeleted,
  onReactivate,
}: McpServerOverviewProps) {
  const [name, setName] = useState(server.name)
  const [description, setDescription] = useState(server.description ?? '')
  const [errors, setErrors] = useState<{ name?: string; description?: string }>({})
  const [saveError, setSaveError] = useState<McpApiError | null>(null)
  const [confirmation, setConfirmation] = useState<LifecycleAction | null>(null)
  const [deleteConfirmationName, setDeleteConfirmationName] = useState('')
  const [lifecycleError, setLifecycleError] = useState<string | null>(null)
  const [endpointCopyState, setEndpointCopyState] = useState<'idle' | 'copied' | 'failed'>('idle')
  const update = useUpdateMcpServerMutation(organizationId, server.id)
  const lifecycle = useMcpServerLifecycleMutation(organizationId, server.id)

  const save = async () => {
    const validated = validateServerBasics(name, description)
    setErrors(validated.errors)
    if (Object.keys(validated.errors).length > 0) return
    setSaveError(null)
    try {
      await update.mutateAsync({
        expected_version: server.version,
        name: validated.name,
        description: validated.description || null,
      })
    } catch (error) {
      const apiError = error instanceof McpApiError
        ? error
        : new McpApiError(0, 'UNKNOWN', 'The server could not be updated.')
      setSaveError(apiError)
    }
  }

  const runLifecycle = async () => {
    if (!confirmation) return
    const action = confirmation
    setLifecycleError(null)
    try {
      await lifecycle.mutateAsync(action)
      setConfirmation(null)
      if (action === 'delete') onDeleted(server.name)
      if (action === 'reactivate') onReactivate()
    } catch (error) {
      setLifecycleError(error instanceof Error ? error.message : 'The server lifecycle action failed.')
    }
  }

  const statusKind = server.status === 'active' ? 'success' : server.status === 'revoked' ? 'warning' : 'archived'
  const scopeLabel = workflowScopeLabel(server.workflow_scope)
  const publicationKind =
    server.publication_status === 'healthy' ? 'success' : 'warning'
  const confirmationCopy = confirmation === 'delete'
    ? { title: `Delete ${server.name}?`, description: 'The server will be removed from Settings, all credentials will stop working, and it cannot be reactivated.', label: 'Delete server', destructive: true }
    : confirmation === 'revoke'
      ? { title: `Revoke ${server.name}?`, description: 'Connected clients will stop working immediately. All existing server keys are permanently revoked. Reactivating the server will require a new key.', label: 'Revoke server', destructive: true }
      : { title: `Reactivate ${server.name}?`, description: 'Reactivating restores the server configuration, but it does not restore revoked keys.', label: 'Reactivate and create key', destructive: false }

  const formatDate = (value: string) =>
    new Intl.DateTimeFormat(undefined, { dateStyle: 'medium', timeStyle: 'short' }).format(
      new Date(value)
    )

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center gap-2">
        <span className={cn('rounded-full px-1.5 py-0.5 text-2xs font-medium capitalize', statusBadgeClass[statusKind])}>{server.status === 'active' && activeKeyCount === 0 ? 'Active · needs key' : server.status}</span>
        <span className={cn('rounded-full px-1.5 py-0.5 text-2xs font-medium', statusBadgeClass[publicationKind])}>
          {server.publication_status === 'healthy'
            ? 'Healthy publication'
            : 'Degraded publication'}
        </span>
        <span className="rounded-full bg-fill-2 px-1.5 py-0.5 text-2xs font-medium">Private</span>
        <span className="rounded-full bg-fill-2 px-1.5 py-0.5 text-2xs font-medium">Static MCP keys</span>
      </div>

      <dl className="grid gap-px overflow-hidden rounded-lg border border-fill-2 bg-fill-2 sm:grid-cols-3">
        <div className="bg-card p-3"><dt className="text-[11px] text-(--text-secondary)">Enabled tools</dt><dd className="mt-1 font-mono text-sm font-medium">{enabledToolCount ?? '—'}</dd></div>
        <div className="bg-card p-3"><dt className="text-[11px] text-(--text-secondary)">Attention tools</dt><dd className="mt-1 font-mono text-sm font-medium">{attentionToolCount ?? '—'}</dd></div>
        <div className="bg-card p-3"><dt className="text-[11px] text-(--text-secondary)">Active keys</dt><dd className="mt-1 font-mono text-sm font-medium">{activeKeyCount ?? '—'}</dd></div>
      </dl>

      <div className="rounded-lg border border-fill-2 bg-card px-3 py-2.5">
        <div className="flex items-center justify-between gap-4">
          <div>
            <p className="text-xs text-(--text-secondary)">Workflow scope</p>
            <p className="mt-0.5 text-xs text-(--text-secondary)">
              Workflow scope is immutable. To change it, create a new MCP server.
            </p>
          </div>
          <p className="text-xs font-medium text-(--text-primary)">{scopeLabel}</p>
        </div>
        <dl className="mt-3 grid grid-cols-2 gap-2 border-t border-fill-2 pt-3 sm:grid-cols-4">
          <div>
            <dt className="text-xs text-(--text-secondary)">Current</dt>
            <dd className="text-xs">{server.workflow_tool_counts.current}</dd>
          </div>
          <div>
            <dt className="text-xs text-(--text-secondary)">Invalid</dt>
            <dd className="text-xs">{server.workflow_tool_counts.invalid}</dd>
          </div>
          <div>
            <dt className="text-xs text-(--text-secondary)">Archived</dt>
            <dd className="text-xs">{server.workflow_tool_counts.archived}</dd>
          </div>
          <div>
            <dt className="text-xs text-(--text-secondary)">Unmaterialized</dt>
            <dd className="text-xs">{server.workflow_tool_counts.unmaterialized}</dd>
          </div>
        </dl>
        {server.workflow_scope_issues.length > 0 ? (
          <ul className="mt-3 space-y-1 border-t border-fill-2 pt-3 text-xs text-(--status-warning-1)">
            {server.workflow_scope_issues.map(issue => (
              <li key={`${issue.code}-${issue.workflow_id}`}>
                {issue.workflow_name}: <code>{issue.code}</code>
              </li>
            ))}
          </ul>
        ) : null}
      </div>

      <div className="space-y-4 rounded-lg border border-fill-2 bg-card p-4">
        <div><h3 className="text-sm font-medium">Server details</h3><p className="mt-1 text-[11px] text-(--text-secondary)">Metadata changes use optimistic concurrency against version <code>{server.version}</code>.</p></div>
        <div className="space-y-1.5"><Label htmlFor="mcp-detail-name">Server name</Label><Input id="mcp-detail-name" name="mcp-detail-name" autoComplete="off" value={name} onChange={event => setName(event.target.value)} aria-invalid={Boolean(errors.name)} disabled={server.status === 'deleted'} />{errors.name ? <p role="alert" className="text-[11px] text-destructive">{errors.name}</p> : null}</div>
        <div className="space-y-1.5"><Label htmlFor="mcp-detail-description">Description</Label><Textarea id="mcp-detail-description" name="mcp-detail-description" autoComplete="off" value={description} onChange={event => setDescription(event.target.value)} aria-invalid={Boolean(errors.description)} disabled={server.status === 'deleted'} />{errors.description ? <p role="alert" className="text-[11px] text-destructive">{errors.description}</p> : null}</div>
        {saveError ? (
          <div role="alert" className="rounded-lg border border-(--status-danger-br) bg-(--status-danger-0) p-3">
            <div className="flex gap-2"><AlertCircle size={14} strokeWidth={1.5} className="mt-0.5 shrink-0 text-(--status-danger-1)" aria-hidden /><div className="min-w-0 flex-1"><p className="text-xs font-medium">{saveError.code === 'VERSION_CONFLICT' ? 'This server changed while you were editing it. Review the latest configuration before saving again.' : 'Could not save server details.'}</p>{saveError.code === 'VERSION_CONFLICT' ? <dl className="mt-2 grid gap-2 rounded-md bg-card/70 p-2 text-[11px] sm:grid-cols-2"><div><dt className="text-(--text-secondary)">Latest name</dt><dd>{server.name}</dd><dt className="mt-1 text-(--text-secondary)">Latest description</dt><dd>{server.description || 'None'}</dd></div><div><dt className="text-(--text-secondary)">Your proposed name</dt><dd>{name}</dd><dt className="mt-1 text-(--text-secondary)">Your proposed description</dt><dd>{description || 'None'}</dd></div></dl> : <p className="mt-1 text-[11px] text-(--text-secondary)">{saveError.message}</p>}</div></div>
          </div>
        ) : null}
        <div className="flex justify-end"><Button onClick={save} disabled={update.isPending || server.status === 'deleted' || (name === server.name && description === (server.description ?? ''))}><Save size={14} strokeWidth={2} aria-hidden />{update.isPending ? 'Saving…' : 'Save changes'}</Button></div>
      </div>

      <div className="rounded-lg border border-fill-2 bg-card p-4">
        <h3 className="text-sm font-medium">Endpoint</h3>
        <div className="mt-2 flex items-center gap-2 rounded-lg bg-fill-2 p-2">
          <code className="min-w-0 flex-1 truncate text-[11px]">{server.serve_url}</code>
          <Button variant="ghost" size="icon-sm" onClick={async () => { try { await navigator.clipboard.writeText(server.serve_url); setEndpointCopyState('copied') } catch { setEndpointCopyState('failed') } }} aria-label="Copy server URL">{endpointCopyState === 'copied' ? <Check size={14} strokeWidth={1.5} aria-hidden /> : <Copy size={14} strokeWidth={1.5} aria-hidden />}</Button>
        </div>
        <p aria-live="polite" className="sr-only">{endpointCopyState === 'copied' ? 'Server URL copied.' : endpointCopyState === 'failed' ? 'Could not copy the server URL. Select it and copy it manually.' : ''}</p>
        <p className="mt-2 text-[11px] text-(--text-tier-3)">Direct ChatGPT connection is not available yet.</p>
        <dl className="mt-4 grid gap-2 text-[11px] sm:grid-cols-2">
          <div><dt className="text-(--text-secondary)">Server ID</dt><dd><code className="break-all">{server.id}</code></dd></div>
          <div><dt className="text-(--text-secondary)">Configuration version</dt><dd className="font-mono">{server.version}</dd></div>
          <div><dt className="text-(--text-secondary)">Created</dt><dd className="font-mono">{formatDate(server.created_at)}</dd></div>
          <div><dt className="text-(--text-secondary)">Updated</dt><dd className="font-mono">{formatDate(server.updated_at)}</dd></div>
        </dl>
      </div>

      {confirmation ? (
        <McpInlineConfirmation
          title={confirmationCopy.title}
          description={confirmationCopy.description}
          confirmLabel={confirmationCopy.label}
          destructive={confirmationCopy.destructive}
          pending={lifecycle.isPending}
          confirmDisabled={confirmation === 'delete' && deleteConfirmationName !== server.name}
          onCancel={() => {
            setConfirmation(null)
            setDeleteConfirmationName('')
            setLifecycleError(null)
          }}
          onConfirm={runLifecycle}
        >
          {confirmation === 'delete' ? (
            <div className="mt-3 space-y-1.5">
              <Label htmlFor="mcp-delete-server-name">Type <span className="font-medium text-(--text-primary)">{server.name}</span> to confirm</Label>
              <Input id="mcp-delete-server-name" name="mcp-delete-server-name" value={deleteConfirmationName} onChange={event => setDeleteConfirmationName(event.target.value)} autoComplete="off" data-inline-settings-focus />
            </div>
          ) : null}
          {lifecycleError ? <p role="alert" className="mt-3 text-[11px] text-destructive">{lifecycleError}</p> : null}
        </McpInlineConfirmation>
      ) : (
        <div className="rounded-lg border border-fill-2 bg-card p-4">
          <h3 className="text-sm font-medium">Lifecycle</h3>
          <p className="mt-1 text-[11px] text-(--text-secondary)">Revoke access temporarily, reactivate it, or permanently delete the server.</p>
          <div className="mt-3 flex flex-wrap gap-2">
            {server.status === 'active' ? <Button variant="outline" onClick={() => setConfirmation('revoke')}><ShieldOff size={14} strokeWidth={1.5} aria-hidden />Revoke</Button> : null}
            {server.status === 'revoked' ? <Button variant="outline" onClick={() => setConfirmation('reactivate')}><RotateCcw size={14} strokeWidth={1.5} aria-hidden />Reactivate</Button> : null}
            {server.status !== 'deleted' ? <Button variant="outline" className="text-destructive" onClick={() => { setDeleteConfirmationName(''); setConfirmation('delete') }}><Trash2 size={14} strokeWidth={1.5} aria-hidden />Delete</Button> : null}
          </div>
        </div>
      )}
    </div>
  )
}
