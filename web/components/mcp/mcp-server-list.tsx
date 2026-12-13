// Modified for the self-hosted version of ModuleX.
'use client'

import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { QueryErrorState } from '@/components/ui/query-error-state'
import { Skeleton } from '@/components/ui/skeleton'
import { useMcpServersQuery } from '@/hooks/use-mcp-publishing-query'
import { statusBadgeClass } from '@/lib/status-styles'
import { getMcpServerViewStatus } from '@/lib/mcp/status'
import { cn } from '@/lib/utils'
import { McpApiError, type McpWorkflowScope } from '@/types/mcp-publishing'
import { ArrowRight, Check, Copy, Lock, Plus, Search, ServerCog } from 'lucide-react'
import { useMemo, useState } from 'react'

interface McpServerListProps {
  organizationId: string
  enabled: boolean
  canManage: boolean
  onCreate: () => void
  onOpen: (serverId: string) => void
}

function workflowScopeLabel(scope: McpWorkflowScope): string {
  return scope === 'all_deployed'
    ? 'All deployed workflows'
    : 'Selected workflows'
}

export function McpServerList({
  organizationId,
  enabled,
  canManage,
  onCreate,
  onOpen,
}: McpServerListProps) {
  const [search, setSearch] = useState('')
  const [copiedServerId, setCopiedServerId] = useState<string | null>(null)
  const [copyError, setCopyError] = useState(false)
  const query = useMcpServersQuery({ organizationId, enabled, canManage })
  const servers = useMemo(() => query.data?.servers ?? [], [query.data?.servers])
  const activeCount = servers.filter(server => server.status === 'active').length
  const filtered = useMemo(() => {
    const needle = search.trim().toLocaleLowerCase()
    if (!needle) return servers
    return servers.filter(server =>
      [server.name, server.description ?? '', server.serve_url]
        .join(' ')
        .toLocaleLowerCase()
        .includes(needle)
    )
  }, [search, servers])

  if (query.isLoading) {
    return (
      <div className="flex min-h-0 flex-1 flex-col" role="status" aria-label="Loading MCP servers">
        <span className="sr-only">Loading MCP servers…</span>
        <div className="mb-3 flex items-center justify-between">
          <Skeleton className="h-8 w-48" />
          <Skeleton className="h-8 w-32" />
        </div>
        <div className="space-y-2">
          {[0, 1, 2].map(index => <Skeleton key={index} className="h-24 w-full rounded-lg" />)}
        </div>
      </div>
    )
  }

  if (query.error instanceof McpApiError && query.error.status === 503) {
    return (
      <div className="flex min-h-0 flex-1 items-center justify-center">
        <div className="max-w-sm text-center">
          <ServerCog size={24} strokeWidth={1.5} className="mx-auto text-(--text-tier-3)" aria-hidden />
          <h3 className="mt-3 text-sm font-medium">MCP publishing unavailable</h3>
          <p className="mt-1 text-xs text-(--text-secondary)">{query.error.message}</p>
          <Button variant="outline" className="mt-4" onClick={() => query.refetch()}>Try again</Button>
        </div>
      </div>
    )
  }

  if (query.error) {
    return (
      <QueryErrorState
        title="Failed to load MCP servers"
        description={query.error instanceof Error ? query.error.message : null}
        onRetry={() => query.refetch()}
        className="my-auto"
      />
    )
  }

  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <div className="flex shrink-0 flex-col gap-3 pb-3 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <h3 className="text-sm font-medium text-(--text-primary)">Organization MCP servers</h3>
          <p className="mt-0.5 text-xs text-(--text-secondary)">
            {activeCount} active · {servers.length} total
            <span className="sr-only"> Summary format: N active and N total.</span>
          </p>
        </div>
          <Button
            size="sm"
            variant="outline"
            data-mcp-create-trigger
            onClick={onCreate}
            className="h-8 shrink-0 px-3 text-xs [&_svg]:size-3.5"
          >
            <Plus size={14} strokeWidth={2} aria-hidden />
            New MCP server
          </Button>
      </div>

      {servers.length === 0 ? (
        <div className="flex flex-1 items-center justify-center rounded-lg border border-dashed border-fill-2 bg-card p-6 text-center">
          <div className="max-w-sm">
            <ServerCog size={24} strokeWidth={1.5} className="mx-auto text-(--text-tier-3)" aria-hidden />
            <h3 className="mt-3 text-sm font-medium">No MCP servers yet</h3>
            <p className="mt-1 text-xs text-(--text-secondary)">
              Create a private MCP server to publish live workflows, Files, and Knowledge capabilities.
            </p>
            <Button
              data-mcp-create-trigger
              className="mt-4 h-8 text-xs [&_svg]:size-3.5"
              onClick={onCreate}
            >
              <Plus size={14} strokeWidth={2} aria-hidden />
              Create MCP server
            </Button>
          </div>
        </div>
      ) : (
        <>
          <div className="relative mb-3 shrink-0">
            <Search size={14} strokeWidth={1.5} className="pointer-events-none absolute left-2.5 top-1/2 -translate-y-1/2 text-(--text-tier-3)" aria-hidden />
            <Input
              value={search}
              onChange={event => setSearch(event.target.value)}
              placeholder="Search by name, description, or URL…"
              name="mcp-server-search"
              autoComplete="off"
              aria-label="Search MCP servers"
              className="h-11 pl-8 md:h-8"
            />
          </div>
          <div className="min-h-0 flex-1 space-y-2 overflow-y-auto overscroll-contain pr-1">
            {filtered.length === 0 ? (
              <p className="rounded-lg border border-dashed border-fill-2 p-6 text-center text-xs text-(--text-secondary)">
                No servers match your search.
              </p>
            ) : filtered.map(server => {
              const status = getMcpServerViewStatus(server)
              const scopeLabel = workflowScopeLabel(server.workflow_scope)
              const publicationKind =
                server.publication_status === 'healthy'
                  ? 'success'
                  : 'warning'
              return (
                <article key={server.id} className="relative overflow-hidden rounded-lg border border-fill-2 bg-card">
                  <button
                    type="button"
                    data-mcp-server-id={server.id}
                    onClick={() => onOpen(server.id)}
                    className="group flex min-h-20 w-full items-start gap-3 p-3 pb-10 text-left transition-colors hover:bg-fill-2 focus:outline-none focus-visible:shadow-focus"
                  >
                    <span className="flex size-8 shrink-0 items-center justify-center rounded-lg bg-fill-2">
                      <ServerCog size={16} strokeWidth={1.5} aria-hidden />
                    </span>
                    <span className="min-w-0 flex-1">
                      <span className="flex flex-wrap items-center gap-2">
                        <span className="truncate text-sm font-medium text-(--text-primary)">{server.name}</span>
                        <span className={cn('rounded-full px-1.5 py-0.5 text-2xs font-medium', statusBadgeClass[status.kind])}>
                          {status.label}
                        </span>
                        <span className="rounded-full bg-fill-2 px-1.5 py-0.5 text-2xs font-medium">Private</span>
                        <span className="rounded-full bg-fill-2 px-1.5 py-0.5 text-2xs font-medium">
                          {scopeLabel}
                        </span>
                        <span className={cn('rounded-full px-1.5 py-0.5 text-2xs font-medium', statusBadgeClass[publicationKind])}>
                          {server.publication_status === 'healthy'
                            ? 'Healthy'
                            : 'Degraded'}
                        </span>
                      </span>
                      {server.description ? (
                        <span className="mt-1 line-clamp-1 block text-xs text-(--text-secondary)">{server.description}</span>
                      ) : null}
                      <span className="mt-1 block text-[11px] text-(--text-tier-3)">
                        {server.workflow_tool_counts.current} current · {server.workflow_tool_counts.invalid} invalid · {server.workflow_tool_counts.unmaterialized} unmaterialized. Updated <span className="font-mono">{new Intl.DateTimeFormat(undefined, { dateStyle: 'medium' }).format(new Date(server.updated_at))}</span>.
                      </span>
                    </span>
                    <ArrowRight size={14} strokeWidth={1.5} className="mt-2 shrink-0 text-(--text-tier-3) group-hover:text-(--text-primary)" aria-hidden />
                  </button>
                  <div className="absolute inset-x-3 bottom-2 flex items-center gap-2 pl-11">
                    <code className="min-w-0 flex-1 select-all truncate text-[11px] text-(--text-tier-3)" title={server.serve_url}>{server.serve_url}</code>
                    <Button
                      variant="ghost"
                      size="icon-sm"
                      aria-label={`Copy ${server.name} server URL`}
                      onClick={async () => {
                        try {
                          await navigator.clipboard.writeText(server.serve_url)
                          setCopiedServerId(server.id)
                          setCopyError(false)
                        } catch {
                          setCopyError(true)
                        }
                      }}
                    >
                      {copiedServerId === server.id ? <Check size={14} strokeWidth={1.5} aria-hidden /> : <Copy size={14} strokeWidth={1.5} aria-hidden />}
                    </Button>
                  </div>
                </article>
              )
            })}
            <p aria-live="polite" className="sr-only">{copyError ? 'Could not copy the server URL. Select it and copy it manually.' : copiedServerId ? 'Server URL copied.' : ''}</p>
          </div>
        </>
      )}
    </div>
  )
}
