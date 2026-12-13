'use client'

import { McpClientGuidance } from '@/components/mcp/mcp-client-guidance'
import { McpServerKeys } from '@/components/mcp/mcp-server-keys'
import { McpServerOverview } from '@/components/mcp/mcp-server-overview'
import { McpServerTools } from '@/components/mcp/mcp-server-tools'
import { Button } from '@/components/ui/button'
import { QueryErrorState } from '@/components/ui/query-error-state'
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select'
import { Skeleton } from '@/components/ui/skeleton'
import {
  useMcpBuiltinToolsQuery,
  useMcpKeysQuery,
  useMcpServerQuery,
  useMcpWorkflowToolsQuery,
} from '@/hooks/use-mcp-publishing-query'
import { coalesceBuiltinTools, getMcpKeyViewStatus } from '@/lib/mcp/status'
import { cn } from '@/lib/utils'
import type { McpDetailSection, McpServer, OneTimeMcpKey } from '@/types/mcp-publishing'
import { ArrowLeft, Cable, KeyRound, Settings2, Wrench } from 'lucide-react'

const DETAIL_SECTIONS = ['overview', 'tools', 'keys', 'connect'] as const

const SECTION_DETAILS: Record<McpDetailSection, { label: string; icon: typeof Settings2 }> = {
  overview: { label: 'Overview', icon: Settings2 },
  tools: { label: 'Tools', icon: Wrench },
  keys: { label: 'Keys', icon: KeyRound },
  connect: { label: 'Connect', icon: Cable },
}

interface McpServerDetailProps {
  organizationId: string
  serverId: string
  section: McpDetailSection
  enabled: boolean
  canManage: boolean
  onSectionChange: (section: McpDetailSection) => void
  onBack: () => void
  onDeleted: (serverName: string) => void
  onOneTimeKey: (server: McpServer, key: OneTimeMcpKey) => void
  onSecretOperationStart: (organizationId: string) => string
  onSecretOperationEnd: (operationId: string) => void
}

export function McpServerDetail({
  organizationId,
  serverId,
  section,
  enabled,
  canManage,
  onSectionChange,
  onBack,
  onDeleted,
  onOneTimeKey,
  onSecretOperationStart,
  onSecretOperationEnd,
}: McpServerDetailProps) {
  const query = useMcpServerQuery({ organizationId, serverId, enabled, canManage })
  const keysQuery = useMcpKeysQuery({ organizationId, serverId, enabled, canManage })
  const workflowToolsQuery = useMcpWorkflowToolsQuery({ organizationId, serverId, enabled, canManage })
  const builtinToolsQuery = useMcpBuiltinToolsQuery({ organizationId, serverId, enabled, canManage })

  if (query.isLoading) return <div role="status" aria-label="Loading MCP server" className="space-y-3"><Skeleton className="h-12 w-full" /><Skeleton className="h-64 w-full" /></div>
  if (query.error || !query.data) return <QueryErrorState title="Could not load MCP server" description={query.error instanceof Error ? query.error.message : 'The server was not found.'} onRetry={() => query.refetch()} />

  const server = query.data
  const activeWorkflowTools = server.workflow_tool_counts.current
  const attentionToolCount =
    server.workflow_tool_counts.invalid +
    server.workflow_tool_counts.unmaterialized
  const enabledBuiltinTools = coalesceBuiltinTools(builtinToolsQuery.data?.tools ?? []).filter(tool => tool.enabled).length
  const activeKeyCount = keysQuery.data?.keys.filter(key => getMcpKeyViewStatus(key).active).length ?? null
  const enabledToolCount = workflowToolsQuery.data && builtinToolsQuery.data
    ? activeWorkflowTools + enabledBuiltinTools
    : null

  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <div className="shrink-0 border-b border-fill-2 pb-3">
        <Button variant="ghost" size="sm" className="-ml-2 mb-2" onClick={onBack}><ArrowLeft size={14} strokeWidth={1.5} aria-hidden />MCP servers</Button>
        <div className="flex min-w-0 items-start gap-3">
          <div className="min-w-0 flex-1"><h3 className="truncate text-base font-medium">{server.name}</h3><code className="mt-1 block truncate text-[11px] text-(--text-tier-3)">{server.serve_url}</code></div>
        </div>
      </div>

      <div className="shrink-0 py-3 md:hidden">
        <Select value={section} onValueChange={value => onSectionChange(value as McpDetailSection)}>
          <SelectTrigger aria-label="MCP server section" className="h-11"><SelectValue /></SelectTrigger>
          <SelectContent>{DETAIL_SECTIONS.map(value => <SelectItem key={value} value={value}>{SECTION_DETAILS[value].label}</SelectItem>)}</SelectContent>
        </Select>
      </div>

      <nav aria-label="MCP server" className="hidden md:flex shrink-0 gap-1 border-b border-fill-2 py-3">
        {DETAIL_SECTIONS.map(value => {
          const Icon = SECTION_DETAILS[value].icon
          return <button key={value} type="button" aria-current={section === value ? 'page' : undefined} onClick={() => onSectionChange(value)} className={cn('flex h-8 items-center gap-2 rounded-md px-2.5 text-xs text-(--text-secondary) hover:bg-fill-2 hover:text-(--text-primary) focus:outline-none focus-visible:shadow-focus', section === value && 'bg-fill-1 font-medium text-(--text-primary)')}><Icon size={14} strokeWidth={1.5} aria-hidden />{SECTION_DETAILS[value].label}</button>
        })}
      </nav>
      <div className="min-h-0 min-w-0 flex-1 overflow-y-auto overscroll-contain py-3 pr-1 md:py-4">
        {section === 'overview' ? <McpServerOverview organizationId={organizationId} server={server} activeKeyCount={activeKeyCount} enabledToolCount={enabledToolCount} attentionToolCount={workflowToolsQuery.data ? attentionToolCount : null} onDeleted={onDeleted} onReactivate={() => onSectionChange('keys')} /> : null}
        {section === 'tools' ? <McpServerTools organizationId={organizationId} server={server} enabled={enabled} canManage={canManage} /> : null}
        {section === 'keys' ? <McpServerKeys organizationId={organizationId} serverId={serverId} serverStatus={server.status} enabled={enabled} canManage={canManage} onOneTimeKey={key => onOneTimeKey(server, key)} onSecretOperationStart={onSecretOperationStart} onSecretOperationEnd={onSecretOperationEnd} /> : null}
        {section === 'connect' ? <McpClientGuidance serveUrl={server.serve_url} /> : null}
      </div>
    </div>
  )
}
