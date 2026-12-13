'use client'

import * as React from 'react'

import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { QueryErrorState } from '@/components/ui/query-error-state'
import { Skeleton } from '@/components/ui/skeleton'
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select'
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from '@/components/ui/table'
import { CopyButton } from '@/components/projects/copy-button'
import { useProjectEndpoints, useProjectExternalUsers, useProjectLogs, LOGS_PAGE_SIZE } from '@/hooks/use-projects'
import { requestOutcomeLabel, statusClassKind } from '@/lib/projects/status'
import { statusBadgeClass } from '@/lib/status-styles'
import { cn } from '@/lib/utils'
import type { ProjectDetail, ProjectLogsQuery } from '@/types/projects'

const ALL = 'all'

const TIME_RANGES = [
  { id: '1h', label: 'Last hour', ms: 60 * 60 * 1000 },
  { id: '24h', label: 'Last 24 hours', ms: 24 * 60 * 60 * 1000 },
  { id: '7d', label: 'Last 7 days', ms: 7 * 24 * 60 * 60 * 1000 },
  { id: '30d', label: 'Last 30 days', ms: 30 * 24 * 60 * 60 * 1000 },
  { id: ALL, label: 'All time', ms: null },
] as const

type TimeRangeId = (typeof TIME_RANGES)[number]['id']

/** Lower bound for a range preset, read once per selection (never during render). */
function sinceFor(range: TimeRangeId): string | undefined {
  const preset = TIME_RANGES.find(item => item.id === range)
  return preset?.ms ? new Date(Date.now() - preset.ms).toISOString() : undefined
}

function formatDuration(ms: number | null): string {
  if (ms === null) return '—'
  return ms < 1000 ? `${Math.round(ms)}ms` : `${(ms / 1000).toFixed(2)}s`
}

function formatBytes(bytes: number | null): string {
  if (bytes === null) return '—'
  if (bytes < 1024) return `${bytes} B`
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`
}

/**
 * Request log. The backend stores a body HASH and a byte count only — never the
 * bodies — so there is deliberately no body viewer here; the hash rides the
 * bytes cell's title as the one thing you can correlate against.
 *
 * `status` is the outcome (succeeded / timed_out / running / …), NOT an HTTP
 * code; the HTTP mapping arrives separately as `status_class`, whose fourth
 * value `pending` marks an in-flight request and cannot be filtered on.
 */
export function LogsTab({ project }: { project: ProjectDetail }) {
  const [endpointId, setEndpointId] = React.useState<string>(ALL)
  const [statusClass, setStatusClass] = React.useState<string>(ALL)
  const [externalUserId, setExternalUserId] = React.useState<string>(ALL)
  const [range, setRange] = React.useState<TimeRangeId>('24h')
  const [page, setPage] = React.useState(0)

  const endpointsQuery = useProjectEndpoints(project.id)
  const usersQuery = useProjectExternalUsers(project.id, 0)

  /**
   * The window's lower bound is pinned when the range is picked, not recomputed
   * per render — `since` is part of the query key, so a clock read during render
   * would mint a new key every render and refetch forever.
   */
  const [since, setSince] = React.useState<string | undefined>(() => sinceFor('24h'))

  const query = React.useMemo<ProjectLogsQuery>(
    () => ({
      ...(endpointId !== ALL ? { endpoint_id: endpointId } : {}),
      ...(statusClass !== ALL
        ? { status_class: statusClass as ProjectLogsQuery['status_class'] }
        : {}),
      ...(externalUserId !== ALL ? { external_user_id: externalUserId } : {}),
      ...(since ? { since } : {}),
      limit: LOGS_PAGE_SIZE,
      offset: page * LOGS_PAGE_SIZE,
    }),
    [endpointId, statusClass, externalUserId, since, page]
  )

  const logsQuery = useProjectLogs(project.id, query)

  // Any filter change invalidates the current page position.
  const resetPage = <T,>(setter: (value: T) => void) => (value: T) => {
    setter(value)
    setPage(0)
  }

  const logs = logsQuery.data?.items ?? []
  const total = logsQuery.data?.total ?? 0
  const hasNextPage = (page + 1) * LOGS_PAGE_SIZE < total

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-2">
        <Select value={endpointId} onValueChange={resetPage(setEndpointId)}>
          <SelectTrigger className="w-auto min-w-40" aria-label="Filter by endpoint">
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            <SelectItem value={ALL}>All endpoints</SelectItem>
            {(endpointsQuery.data ?? []).map(endpoint => (
              <SelectItem key={endpoint.id} value={endpoint.id}>
                {endpoint.path}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>

        <Select value={statusClass} onValueChange={resetPage(setStatusClass)}>
          <SelectTrigger className="w-auto min-w-32" aria-label="Filter by status">
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            <SelectItem value={ALL}>All statuses</SelectItem>
            <SelectItem value="2xx">Success (2xx)</SelectItem>
            <SelectItem value="4xx">Client error (4xx)</SelectItem>
            <SelectItem value="5xx">Server error (5xx)</SelectItem>
            {/* Isolates in-flight requests — the way to find stuck calls. */}
            <SelectItem value="pending">Still running</SelectItem>
          </SelectContent>
        </Select>

        <Select value={externalUserId} onValueChange={resetPage(setExternalUserId)}>
          <SelectTrigger className="w-auto min-w-40" aria-label="Filter by external user">
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            <SelectItem value={ALL}>All external users</SelectItem>
            {(usersQuery.data?.items ?? []).map(user => (
              <SelectItem key={user.id} value={user.id}>
                {user.email || user.display_name || user.subject}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>

        <Select
          value={range}
          onValueChange={resetPage((value: string) => {
            setRange(value as TimeRangeId)
            setSince(sinceFor(value as TimeRangeId))
          })}
        >
          <SelectTrigger className="w-auto min-w-36" aria-label="Filter by time range">
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            {TIME_RANGES.map(item => (
              <SelectItem key={item.id} value={item.id}>
                {item.label}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
      </div>

      {logsQuery.error ? (
        <QueryErrorState
          description={(logsQuery.error as Error).message}
          onRetry={() => {
            void logsQuery.refetch()
          }}
        />
      ) : logsQuery.isLoading ? (
        <Skeleton className="h-64 w-full rounded-xl" />
      ) : (
        <>
          <div className="overflow-hidden rounded-xl border border-fill-2 bg-card">
            <Table>
              <TableHeader>
                <TableRow className="hover:bg-transparent">
                  <TableHead className="h-9 px-3">Time</TableHead>
                  <TableHead className="h-9 px-3">Endpoint</TableHead>
                  <TableHead className="h-9 px-3">External user</TableHead>
                  <TableHead className="h-9 px-3">Status</TableHead>
                  <TableHead className="h-9 px-3">Error</TableHead>
                  <TableHead className="h-9 px-3">Duration</TableHead>
                  <TableHead className="h-9 px-3">Bytes</TableHead>
                  <TableHead className="h-9 px-3">Request ID</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {logs.length === 0 ? (
                  <TableRow className="hover:bg-transparent">
                    <TableCell colSpan={8} className="h-24 text-center text-muted-foreground">
                      No requests match these filters
                    </TableCell>
                  </TableRow>
                ) : (
                  logs.map(log => (
                    <TableRow key={log.request_id} className="h-10">
                      <TableCell className="whitespace-nowrap px-3 py-2 font-mono text-xs">
                        {new Date(log.created_at).toLocaleString()}
                      </TableCell>
                      <TableCell className="px-3 py-2 font-mono text-xs">
                        {log.endpoint_name ?? '—'}
                      </TableCell>
                      <TableCell className="max-w-40 truncate px-3 py-2 font-mono text-xs">
                        {log.external_user_subject ?? '—'}
                      </TableCell>
                      <TableCell className="px-3 py-2">
                        <Badge
                          className={cn(
                            'before:border-transparent',
                            statusBadgeClass[statusClassKind[log.status_class] ?? 'info']
                          )}
                          title={
                            log.status_class === 'pending'
                              ? 'Still running — no HTTP status yet'
                              : log.status_class
                          }
                        >
                          {requestOutcomeLabel[log.status] ?? log.status}
                        </Badge>
                      </TableCell>
                      <TableCell className="px-3 py-2">
                        {log.error_code ? (
                          <div className="flex items-center gap-1">
                            <span className="font-mono text-xs">{log.error_code}</span>
                            {log.retryable && <Badge variant="outline">retryable</Badge>}
                          </div>
                        ) : (
                          <span className="font-mono text-xs">—</span>
                        )}
                      </TableCell>
                      <TableCell className="px-3 py-2 font-mono text-xs tabular-nums">
                        {formatDuration(log.duration_ms)}
                      </TableCell>
                      <TableCell
                        className="whitespace-nowrap px-3 py-2 font-mono text-xs tabular-nums"
                        title={log.request_sha256 ? `request ${log.request_sha256}` : undefined}
                      >
                        {formatBytes(log.request_bytes)} / {formatBytes(log.output_bytes)}
                      </TableCell>
                      <TableCell className="px-3 py-2">
                        <div className="flex items-center gap-1">
                          <span
                            className="max-w-24 truncate font-mono text-xs"
                            title={
                              log.correlation_id
                                ? `correlation ${log.correlation_id}`
                                : undefined
                            }
                          >
                            {log.request_id}
                          </span>
                          <CopyButton value={log.request_id} label="request ID" />
                        </div>
                      </TableCell>
                    </TableRow>
                  ))
                )}
              </TableBody>
            </Table>
          </div>

          {(page > 0 || hasNextPage) && (
            <div className="flex items-center justify-between">
              <span className="text-xs text-(--text-tier-3)">
                {total} {total === 1 ? 'request' : 'requests'}
              </span>
              <div className="flex gap-2">
                <Button
                  variant="outline"
                  size="sm"
                  disabled={page === 0}
                  onClick={() => setPage(current => Math.max(0, current - 1))}
                >
                  Previous
                </Button>
                <Button
                  variant="outline"
                  size="sm"
                  disabled={!hasNextPage}
                  onClick={() => setPage(current => current + 1)}
                >
                  Next
                </Button>
              </div>
            </div>
          )}
        </>
      )}
    </div>
  )
}
