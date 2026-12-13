'use client'

import { Button } from '@/components/ui/button'
import { Checkbox } from '@/components/ui/checkbox'
import {
  mcpPublishingKeys,
  useMcpWorkflowCandidatesQuery,
} from '@/hooks/use-mcp-publishing-query'
import { mcpPublishingErrorMessage } from '@/lib/mcp/error-messages'
import {
  candidateToWorkflowToolInput,
  toggleWorkflowCandidate,
} from '@/lib/mcp/workflow-candidates'
import {
  McpApiError,
  type CreateMcpWorkflowToolInput,
} from '@/types/mcp-publishing'
import { useQueryClient } from '@tanstack/react-query'
import { AlertCircle, Loader2 } from 'lucide-react'
import { useMemo } from 'react'

interface McpWorkflowSelectorProps {
  organizationId: string
  enabled: boolean
  value: CreateMcpWorkflowToolInput[]
  onChange: (value: CreateMcpWorkflowToolInput[]) => void
  disabled?: boolean
  excludedWorkflowIds?: string[]
  maxSelections?: number
}

export function McpWorkflowSelector({
  organizationId,
  enabled,
  value,
  onChange,
  disabled = false,
  excludedWorkflowIds = [],
  maxSelections,
}: McpWorkflowSelectorProps) {
  const queryClient = useQueryClient()
  const query = useMcpWorkflowCandidatesQuery({
    organizationId,
    enabled,
    canManage: true,
  })
  const candidates = useMemo(() => {
    const byId = new Map(
      (query.data?.pages ?? [])
        .flatMap(page => page.items)
        .map(candidate => [candidate.workflow_id, candidate])
    )
    return [...byId.values()]
  }, [query.data?.pages])
  const excluded = new Set(excludedWorkflowIds)
  const reloadCandidates = () => {
    if (
      query.error instanceof McpApiError &&
      query.error.code === 'INVALID_CURSOR'
    ) {
      return queryClient.resetQueries({
        queryKey: mcpPublishingKeys.workflowCandidates(organizationId),
      })
    }
    return query.refetch()
  }

  if (query.isLoading) {
    return (
      <div
        role="status"
        aria-label="Loading deployed workflows"
        className="flex min-h-16 items-center justify-center text-(--text-secondary)"
      >
        <Loader2
          size={14}
          strokeWidth={1.5}
          className="animate-spin"
          aria-hidden
        />
        <span className="sr-only">Loading deployed workflows…</span>
      </div>
    )
  }

  if (query.error) {
    return (
      <div
        role="alert"
        className="flex items-start gap-2 rounded-md border border-(--status-danger-br) bg-(--status-danger-0) px-2.5 py-2"
      >
        <AlertCircle
          size={14}
          strokeWidth={1.5}
          className="mt-0.5 shrink-0 text-(--status-danger-1)"
          aria-hidden
        />
        <div className="min-w-0 flex-1">
          <p className="text-xs font-medium">Could not load deployed workflows</p>
          <p className="mt-0.5 text-xs text-(--text-secondary)">
            {mcpPublishingErrorMessage(query.error)}
          </p>
        </div>
        <Button
          type="button"
          variant="outline"
          size="sm"
          onClick={reloadCandidates}
        >
          Reload
        </Button>
      </div>
    )
  }

  if (candidates.length === 0) {
    return (
      <div className="rounded-md border border-dashed border-fill-2 px-3 py-3 text-center text-xs text-(--text-secondary)">
        No deployed workflows are available.
      </div>
    )
  }

  return (
    <div>
      <div className="max-h-40 divide-y divide-fill-2 overflow-y-auto rounded-md border border-fill-2 bg-card">
        {candidates.map(candidate => {
          const checked = value.some(
            tool => tool.workflow_id === candidate.workflow_id
          )
          const alreadyPublished = excluded.has(candidate.workflow_id)
          const selectionLimitReached = Boolean(
            maxSelections &&
              maxSelections > 1 &&
              !checked &&
              value.length >= maxSelections
          )
          const unavailableReason = alreadyPublished
            ? 'Already published on this server.'
            : !candidate.eligible
              ? candidate.ineligible_reason ??
                'This workflow is not eligible for MCP publishing.'
              : selectionLimitReached
                ? `You can select up to ${maxSelections} workflows.`
                : null
          const reasonId = `mcp-workflow-candidate-${candidate.workflow_id}-reason`
          return (
            <label
              key={candidate.workflow_id}
              className="flex min-h-10 items-start gap-2.5 px-2.5 py-2 hover:bg-fill-2"
            >
              <Checkbox
                checked={checked}
                disabled={
                  !candidate.eligible ||
                  alreadyPublished ||
                  selectionLimitReached ||
                  disabled
                }
                onCheckedChange={next => {
                  if (next && maxSelections === 1) {
                    onChange([candidateToWorkflowToolInput(candidate)])
                    return
                  }
                  if (
                    next &&
                    maxSelections &&
                    value.length >= maxSelections
                  ) {
                    return
                  }
                  onChange(
                    toggleWorkflowCandidate(
                      value,
                      candidate,
                      Boolean(next)
                    )
                  )
                }}
                aria-label={`Select ${candidate.name}`}
                aria-describedby={unavailableReason ? reasonId : undefined}
              />
              <span className="min-w-0 flex-1">
                <span className="flex items-center justify-between gap-3">
                  <span className="truncate text-xs font-medium text-(--text-primary)">
                    {candidate.name}
                  </span>
                  <span className="shrink-0 font-mono text-2xs text-(--text-tier-3)">
                    Live v{candidate.live_deployment_version}
                  </span>
                </span>
                {candidate.description ? (
                  <span className="mt-0.5 line-clamp-1 block text-xs text-(--text-secondary)">
                    {candidate.description}
                  </span>
                ) : null}
                {unavailableReason ? (
                  <span
                    id={reasonId}
                    className="mt-0.5 block text-xs text-(--status-warning-1)"
                  >
                    {unavailableReason}
                  </span>
                ) : null}
              </span>
            </label>
          )
        })}
      </div>
      <div className="mt-1.5 flex items-center justify-between gap-3">
        <p aria-live="polite" className="text-xs text-(--text-secondary)">
          {value.length} selected
          {maxSelections && maxSelections > 1
            ? ` · ${maxSelections} maximum`
            : ''}
        </p>
        {query.hasNextPage ? (
          <Button
            type="button"
            variant="ghost"
            size="sm"
            disabled={query.isFetchingNextPage}
            onClick={() => query.fetchNextPage()}
          >
            {query.isFetchingNextPage ? 'Loading…' : 'Load more workflows'}
          </Button>
        ) : null}
      </div>
    </div>
  )
}
