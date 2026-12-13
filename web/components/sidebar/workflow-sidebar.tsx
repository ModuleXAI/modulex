'use client'

import { Plus, ChevronDown, ChevronRight, Loader2 } from 'lucide-react'
import React, { useState, useEffect, useCallback, useMemo } from 'react'
import type { WorkflowListItem } from '@/lib/websocket/types'
import { toast } from 'sonner'
import { usePathname, useRouter } from 'next/navigation'
import { WorkflowSkeleton } from './workflow-skeleton'
import { NodeListPanel } from './node-list-panel'
import { Panel, PanelSearch, panelRowClassName } from '@/components/shell/section-shell'
import { seededEmoji } from '@/lib/seeded-emoji'
import { cn } from '@/lib/utils'
import { useWorkflowListSocket } from '@/hooks/use-workflow-list-socket'
import { markComposerStartFresh } from '@/lib/composer/start-fresh'
import { canvasWorkflowPath } from '@/lib/routes'
import { useAppOrganization } from '@/hooks/use-app-organization'
import { useWorkflowSyncStore } from '@/stores/workflow-sync-store'

const MAX_SIDEBAR_TITLE_LENGTH = 26

function getDisplayTitle(title?: string) {
  const safe = (title ?? '').trim()
  if (!safe) return 'Untitled'
  if (safe.length <= MAX_SIDEBAR_TITLE_LENGTH) return safe
  return `${safe.slice(0, MAX_SIDEBAR_TITLE_LENGTH - 1)}…`
}

interface GroupedWorkflows {
  [category: string]: WorkflowListItem[]
}

// Memoized workflow item to prevent unnecessary re-renders
const WorkflowItem = React.memo(function WorkflowItem({
  workflow,
  isActive,
  onNavigate,
}: {
  workflow: WorkflowListItem
  isActive: boolean
  onNavigate: (e: React.MouseEvent, url: string) => void
}) {
  const displayTitle = getDisplayTitle(workflow.name)
  const url = canvasWorkflowPath(workflow.id)

  return (
    <li className="w-full">
      <a
        href={url}
        onClick={(e) => onNavigate(e, url)}
        data-active={isActive || undefined}
        aria-current={isActive ? 'page' : undefined}
        className={cn('cursor-pointer overflow-hidden', panelRowClassName(isActive))}
      >
          <div className="flex items-center w-full">
            <div className="truncate select-none flex-1" title={workflow.name}>
              <span className="font-emoji" aria-hidden="true">{seededEmoji(workflow.id)}</span>{' '}
              {displayTitle}
            </div>
          </div>
      </a>
    </li>
  )
})

export function WorkflowSidebar() {
  // Get workflow list from WebSocket store (real-time updates)
  const workflowList = useWorkflowSyncStore((state) => state.workflowList)
  const workflowListLoaded = useWorkflowSyncStore((state) => state.workflowListLoaded)

  const [isCreating, setIsCreating] = useState(false)
  const [collapsedCategories, setCollapsedCategories] = useState<Set<string>>(new Set())
  const [query, setQuery] = useState('')

  const pathname = usePathname()
  const router = useRouter()
  const { organizationId } = useAppOrganization()

  // The draggable node list only makes sense with a canvas open — the list
  // page and /new (create+redirect) render the workflows half full-height.
  const canvasId = pathname?.match(/^\/canvas\/([^/]+)$/)?.[1]
  const isCanvasOpen = Boolean(canvasId && canvasId !== 'new')

  // WebSocket hook for workflow creation and updates
  const { createWorkflow, connect } = useWorkflowListSocket(organizationId)

  // Connect to WebSocket on mount to receive workflows_list
  useEffect(() => {
    if (organizationId) {
      connect()
    }
  }, [organizationId, connect])

  // Panel-search filter (reference chats panel): case-insensitive name match,
  // applied before grouping so empty categories drop out with their workflows.
  const filteredList = useMemo(() => {
    const needle = query.trim().toLowerCase()
    if (!needle) return workflowList
    return workflowList.filter(workflow =>
      (workflow.name || 'Untitled').toLowerCase().includes(needle)
    )
  }, [workflowList, query])

  // Group workflows by category and sort
  const groupedWorkflows = useMemo(() => {
    const grouped: GroupedWorkflows = {}

    filteredList.forEach(workflow => {
      const category = workflow.category || 'Uncategorized'
      if (!grouped[category]) {
        grouped[category] = []
      }
      grouped[category].push(workflow)
    })

    // Sort workflows within each category by updated_at (newest first)
    Object.keys(grouped).forEach(category => {
      grouped[category].sort((a, b) => {
        const dateA = new Date(a.updated_at).getTime()
        const dateB = new Date(b.updated_at).getTime()
        return dateB - dateA
      })
    })

    // Sort categories by the newest workflow in each category
    const sortedCategories = Object.keys(grouped).sort((a, b) => {
      const newestInA = new Date(grouped[a][0].updated_at).getTime()
      const newestInB = new Date(grouped[b][0].updated_at).getTime()
      return newestInB - newestInA
    })

    const sortedGrouped: GroupedWorkflows = {}
    sortedCategories.forEach(category => {
      sortedGrouped[category] = grouped[category]
    })

    return sortedGrouped
  }, [filteredList])

  const toggleCategory = useCallback((category: string) => {
    setCollapsedCategories(prev => {
      const newSet = new Set(prev)
      if (newSet.has(category)) {
        newSet.delete(category)
      } else {
        newSet.add(category)
      }
      return newSet
    })
  }, [])

  const handleNavigate = useCallback((e: React.MouseEvent, url: string) => {
    e.preventDefault()
    e.stopPropagation()
    router.push(url)
  }, [router])

  const handleCreateWorkflow = useCallback(async (e: React.MouseEvent) => {
    e.preventDefault()
    e.stopPropagation()

    if (isCreating) return

    setIsCreating(true)

    try {
      const result = await createWorkflow()
      if (result) {
        // Open the composer on a fresh chat for this brand-new workflow.
        markComposerStartFresh(result.workflowId)
        // Navigate to the newly created workflow
        router.push(canvasWorkflowPath(result.workflowId))
      } else {
        // WebSocket creation failed - show error
        toast.error('Failed to create workflow. Please try again.')
      }
    } catch (error) {
      console.error('[WorkflowSidebar] Failed to create workflow:', error)
      toast.error('Failed to create workflow. Please try again.')
    } finally {
      setIsCreating(false)
    }
  }, [createWorkflow, isCreating, router])

  return (
    <Panel
      title="Canvas"
      action={
        <button
          type="button"
          onClick={handleCreateWorkflow}
          disabled={isCreating}
          aria-label={isCreating ? 'Creating workflow' : 'New workflow'}
          aria-busy={isCreating}
          className="surface-trigger flex items-center justify-center w-7 h-7 rounded-md text-foreground"
          title={isCreating ? 'Creating…' : 'New Workflow'}
        >
          {isCreating ? (
            <Loader2 size={14} strokeWidth={1.5} className="motion-safe:animate-spin" />
          ) : (
            <Plus size={14} strokeWidth={2} />
          )}
        </button>
      }
    >
      {workflowListLoaded && workflowList.length > 0 && (
        <PanelSearch value={query} onChange={setQuery} placeholder="Search" />
      )}

      <div className={cn('flex min-h-0 flex-col px-2 pt-1', isCanvasOpen ? 'flex-1 basis-0 pb-2' : 'flex-1')}>
        <div className="flex-1 overflow-y-auto relative no-scrollbar">
          {!workflowListLoaded ? (
            <WorkflowSkeleton />
          ) : workflowList.length === 0 ? (
            <div className="px-2 text-(--text-tier-3) text-xs text-center py-8">
              No workflows yet
            </div>
          ) : filteredList.length === 0 ? (
            <div className="px-2 text-(--text-tier-3) text-xs text-center py-8">
              No matching workflows
            </div>
          ) : (
            <div className="space-y-3">
              {/* Workflow Categories */}
              {Object.entries(groupedWorkflows).map(([category, categoryWorkflows]) => {
                const isCategoryCollapsed = collapsedCategories.has(category)

                return (
                  <div key={category} className="space-y-1">
                    {/* Category Header */}
                    <button
                      type="button"
                      onClick={() => toggleCategory(category)}
                      aria-expanded={!isCategoryCollapsed}
                      aria-label={`${isCategoryCollapsed ? 'Expand' : 'Collapse'} ${category} (${categoryWorkflows.length})`}
                      className={cn(
                        'w-full flex items-center gap-1.5 px-2 py-1 rounded-md group transition-colors',
                        'hover:bg-fill-2'
                      )}
                    >
                      <span aria-hidden="true" className="flex-shrink-0">
                        {isCategoryCollapsed ? (
                          <ChevronRight size={12} strokeWidth={1.5} className="text-(--text-tier-3)" />
                        ) : (
                          <ChevronDown size={12} strokeWidth={1.5} className="text-(--text-tier-3)" />
                        )}
                      </span>
                      <span className="text-2xs font-semibold uppercase tracking-wider text-(--text-secondary)">
                        {category}
                      </span>
                      <span className="ml-auto text-xs text-(--text-tier-3) tabular-nums">
                        {categoryWorkflows.length}
                      </span>
                    </button>

                    {/* Category Workflows */}
                    {!isCategoryCollapsed && (
                      <ul className="flex flex-col space-y-0 pl-1">
                        {categoryWorkflows.map((workflow) => (
                          <WorkflowItem
                            key={workflow.id}
                            workflow={workflow}
                            isActive={pathname === canvasWorkflowPath(workflow.id)}
                            onNavigate={handleNavigate}
                          />
                        ))}
                      </ul>
                    )}
                  </div>
                )
              })}
            </div>
          )}
        </div>
      </div>

      {isCanvasOpen && <NodeListPanel />}
    </Panel>
  )
}
