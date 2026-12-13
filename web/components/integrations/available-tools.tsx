'use client'

import { AnimatedGrid, AnimatedGridItem } from '@/components/animated/animated-grid'
import { SkeletonCard } from '@/components/animated/animated-skeleton'
import { Button } from '@/components/ui/button'
import { cn } from '@/lib/utils'
import { Input } from '@/components/ui/input'
import { SegmentedControl } from '@/components/ui/segmented-control'
import { ToolLogo } from '@/components/ui/tool-logo'
import { useIntegrations } from '@/hooks/use-integrations'
import { track } from '@/lib/analytics'
import { invalidateCredentials, useCredentials } from '@/hooks/use-credentials'
import { getErrorMessage } from '@/lib/utils/get-error-message'
import type { IntegrationGroup } from '@/types/credentials'
import { Grid3X3, LayoutGrid, List, Plus, Search } from 'lucide-react'
import { useRouter, useSearchParams } from 'next/navigation'
import * as React from 'react'
import { AddCredentialDialog } from '@/components/credentials/add-credential-dialog'
import { HeadBar } from '@/components/shell/head-bar'
import { useVirtualizer } from '@tanstack/react-virtual'
import { IntegrationDetail, type AvailableTool } from './integration-detail'
import { CredentialsOverview } from './credentials-overview'

type ViewMode = 'grid' | 'category' | 'list'

// Hook to get responsive column count
function useColumnCount() {
  const [columns, setColumns] = React.useState(1)

  React.useEffect(() => {
    const updateColumns = () => {
      const width = window.innerWidth
      if (width >= 1800) setColumns(7)       // 3xl+ (max 7)
      else if (width >= 1536) setColumns(6)  // 2xl
      else if (width >= 1280) setColumns(5)  // xl
      else if (width >= 1024) setColumns(4)  // lg
      else if (width >= 768) setColumns(4)   // md
      else if (width >= 640) setColumns(3)   // sm
      else setColumns(2)
    }

    updateColumns()
    window.addEventListener('resize', updateColumns)
    return () => window.removeEventListener('resize', updateColumns)
  }, [])

  return columns
}

// Tool Card Component - Memoized for performance
const ToolCard = React.memo(function ToolCard({
  tool,
  onSelectTool,
  getAuthTypeColor,
}: {
  tool: AvailableTool
  onSelectTool: (tool: AvailableTool) => void
  getAuthTypeColor: (authType: string) => string
}) {
  const shortDesc = tool.description?.length > 100
    ? tool.description.substring(0, 100) + '...'
    : tool.description

  return (
    <div
      role="button"
      tabIndex={0}
      aria-label={`View ${tool.display_name}`}
      onClick={() => onSelectTool(tool)}
      onKeyDown={(e) => {
        if (e.key === 'Enter' || e.key === ' ') {
          e.preventDefault()
          onSelectTool(tool)
        }
      }}
      className="bg-card border border-fill-2 rounded-xl tool-card tool-card-padding group cursor-pointer h-full flex flex-col hover:bg-fill-2 focus-visible:bg-fill-2 transition-colors duration-300"
    >
      <div className="flex items-start space-x-2.5 mb-2.5">
        <ToolLogo
          toolName={tool.name}
          logo={tool.logo}
          alt={tool.display_name}
          size="lg"
          className="rounded"
        />
        <div className="flex-1 min-w-0">
          <div className="flex items-center justify-between gap-1">
            <h3 className="tool-card-title mb-0.5 truncate">{tool.display_name}</h3>
            <div className="flex items-center text-xs text-muted-foreground flex-shrink-0">
              {tool.integration_type === 'llm_provider' ? (
                <span>{tool.models?.length || 0} models</span>
              ) : (
                <span>{tool.actions?.length || 0} tools</span>
              )}
            </div>
          </div>
          <p className="tool-card-subtitle truncate">{tool.name}</p>
        </div>
      </div>

      <div className="flex-1">
        <p className="tool-card-description line-clamp-2">{shortDesc}</p>
      </div>

      <div className="flex items-center mt-auto pt-2 gap-1">
        <div className="flex flex-nowrap gap-0.5 overflow-hidden flex-1 min-w-0">
          {(tool.auth_schemas || []).map((schema, idx) => (
            <span key={idx} className={cn('tool-card-badge flex-shrink-0', getAuthTypeColor(schema.auth_type))}>
              {schema.auth_type.toUpperCase()}
            </span>
          ))}
        </div>
      </div>
    </div>
  )
})

// Lazy Category Component - renders tools only when visible
const LazyCategory = React.memo(function LazyCategory({
  category,
  tools,
  onSelectTool,
  getAuthTypeColor,
  columns,
  isFirst,
}: {
  category: string
  tools: AvailableTool[]
  onSelectTool: (tool: AvailableTool) => void
  getAuthTypeColor: (authType: string) => string
  columns: number
  isFirst: boolean
}) {
  const [isVisible, setIsVisible] = React.useState(isFirst) // First category renders immediately
  const ref = React.useRef<HTMLDivElement>(null)

  React.useEffect(() => {
    if (isFirst || isVisible) return // Already visible, no need for observer

    const observer = new IntersectionObserver(
      ([entry]) => {
        if (entry.isIntersecting) {
          setIsVisible(true)
          observer.disconnect()
        }
      },
      { rootMargin: '200px' } // Start loading 200px before visible
    )

    if (ref.current) {
      observer.observe(ref.current)
    }

    return () => observer.disconnect()
  }, [isFirst, isVisible])

  return (
    <div ref={ref} className="space-y-3">
      {/* Category Header - always render */}
      <div className="flex items-center gap-2">
        <div className="w-1.5 h-1.5 rounded-full bg-primary/60" />
        <h3 className="text-xs sm:text-sm font-medium text-foreground">
          {category}
        </h3>
        <span className="text-xs text-muted-foreground">
          ({tools.length})
        </span>
      </div>

      {/* Category Tools Grid - lazy render */}
      <div
        className="grid gap-2"
        style={{
          gridTemplateColumns: `repeat(${columns}, minmax(0, 1fr))`,
          minHeight: isVisible ? undefined : `${Math.ceil(tools.length / columns) * 140}px`,
        }}
      >
        {isVisible && tools.map((tool) => (
          <ToolCard
            key={tool.name}
            tool={tool}
            onSelectTool={onSelectTool}
            getAuthTypeColor={getAuthTypeColor}
          />
        ))}
      </div>
    </div>
  )
})

// Category Grid Component - shows tools grouped by category (when no search query)
function CategoryGrid({
  groups,
  sortedCategories,
  onSelectTool,
  getAuthTypeColor,
}: {
  groups: Record<string, AvailableTool[]>
  sortedCategories: string[]
  onSelectTool: (tool: AvailableTool) => void
  getAuthTypeColor: (authType: string) => string
}) {
  const columns = useColumnCount()

  return (
    <div className="flex-1 min-h-0 overflow-y-auto px-4 sm:px-6 pt-2 pb-6">
      <div className="space-y-6 max-w-[1800px]">
        {sortedCategories.map((category, categoryIndex) => {
          const categoryTools = groups[category]
          if (!categoryTools || categoryTools.length === 0) return null

          return (
            <LazyCategory
              key={category}
              category={category}
              tools={categoryTools}
              onSelectTool={onSelectTool}
              getAuthTypeColor={getAuthTypeColor}
              columns={columns}
              isFirst={categoryIndex < 5} // First 4 categories render immediately
            />
          )
        })}
      </div>
    </div>
  )
}

// List View Component - shows tools in a compact list format with virtualization
function ListView({
  tools,
  onSelectTool,
  getAuthTypeColor,
}: {
  tools: AvailableTool[]
  onSelectTool: (tool: AvailableTool) => void
  getAuthTypeColor: (authType: string) => string
}) {
  const parentRef = React.useRef<HTMLDivElement>(null)

  const rowVirtualizer = useVirtualizer({
    count: tools.length,
    getScrollElement: () => parentRef.current,
    estimateSize: () => 52,
    overscan: 10,
  })

  return (
    <div
      ref={parentRef}
      className="flex-1 min-h-0 min-w-0 overflow-y-auto overflow-x-hidden px-4 sm:px-6 pt-2 pb-6"
    >
      <div
        className="relative w-full"
        style={{ height: `${rowVirtualizer.getTotalSize()}px` }}
      >
        {rowVirtualizer.getVirtualItems().map((virtualRow) => {
          const tool = tools[virtualRow.index]
          return (
            <div
              key={tool.name}
              className="absolute top-0 left-0 w-full"
              style={{
                transform: `translateY(${virtualRow.start}px)`,
                height: `${virtualRow.size}px`,
                paddingBottom: '8px',
              }}
            >
              <div
                role="button"
                tabIndex={0}
                aria-label={`View ${tool.display_name}`}
                onClick={() => onSelectTool(tool)}
                onKeyDown={(e) => {
                  if (e.key === 'Enter' || e.key === ' ') {
                    e.preventDefault()
                    onSelectTool(tool)
                  }
                }}
                className="flex items-center gap-2 sm:gap-3 p-2 sm:p-2.5 rounded-sm border border-fill-2 cursor-pointer hover:bg-fill-2 focus-visible:bg-fill-2 transition-colors duration-200 overflow-hidden h-full"
                style={{ maxWidth: 'calc(100vw - 320px)' }}
              >
                <ToolLogo
                  toolName={tool.name}
                  logo={tool.logo}
                  alt={tool.display_name}
                  size="md"
                  className="rounded shrink-0"
                />
                <div className="flex-1 min-w-0 overflow-hidden">
                  <div className="flex items-center gap-1 sm:gap-2 min-w-0">
                    <h3 className="text-xs sm:text-sm font-medium truncate flex-1 min-w-0">{tool.display_name}</h3>
                    <span className="text-xs text-muted-foreground shrink-0">
                      {tool.integration_type === 'llm_provider'
                        ? `${tool.models?.length || 0} models`
                        : `${tool.actions?.length || 0} tools`}
                    </span>
                  </div>
                  <p className="text-xs text-muted-foreground truncate">{tool.description}</p>
                </div>
                <div className="hidden sm:flex items-center gap-1 shrink-0">
                  {(tool.auth_schemas || []).slice(0, 2).map((schema, idx) => (
                    <span key={idx} className={cn('tool-card-badge', getAuthTypeColor(schema.auth_type))}>
                      {schema.auth_type.toUpperCase()}
                    </span>
                  ))}
                </div>
              </div>
            </div>
          )
        })}
      </div>
    </div>
  )
}

// Virtual Grid Component for tools (used when searching - no pagination)
function VirtualToolGrid({
  tools,
  onSelectTool,
  getAuthTypeColor,
}: {
  tools: AvailableTool[]
  onSelectTool: (tool: AvailableTool) => void
  getAuthTypeColor: (authType: string) => string
}) {
  const parentRef = React.useRef<HTMLDivElement>(null)
  const columns = useColumnCount()

  // Calculate rows from items
  const rowCount = Math.ceil(tools.length / columns)

  // Gap between rows in pixels
  const rowGap = 8

  const rowVirtualizer = useVirtualizer({
    count: rowCount,
    getScrollElement: () => parentRef.current,
    estimateSize: () => 160,
    overscan: 3,
    measureElement: (element) => {
      return element.getBoundingClientRect().height + rowGap
    },
  })

  const virtualRows = rowVirtualizer.getVirtualItems()

  return (
    <div
      ref={parentRef}
      className="flex-1 min-h-0 overflow-y-auto px-4 sm:px-6 pt-2"
    >
      <div
        className="relative w-full max-w-[1800px]"
        style={{ height: `${rowVirtualizer.getTotalSize()}px` }}
      >
        {virtualRows.map((virtualRow) => {
          const startIndex = virtualRow.index * columns
          const rowTools = tools.slice(startIndex, startIndex + columns)

          return (
            <div
              key={virtualRow.key}
              data-index={virtualRow.index}
              ref={rowVirtualizer.measureElement}
              className="absolute top-0 left-0 w-full grid gap-2"
              style={{
                transform: `translateY(${virtualRow.start}px)`,
                gridTemplateColumns: `repeat(${columns}, minmax(0, 1fr))`,
              }}
            >
              {rowTools.map((tool, colIndex) => {
                const globalIndex = startIndex + colIndex
                return (
                  <ToolCard
                    key={`${tool.name}-${globalIndex}`}
                    tool={tool}
                    onSelectTool={onSelectTool}
                    getAuthTypeColor={getAuthTypeColor}
                  />
                )
              })}
            </div>
          )
        })}
      </div>
    </div>
  )
}

type SelectedIntegration = { name: string; type?: string }

export default function AvailableTools() {
  const router = useRouter()
  const searchParams = useSearchParams()

  // Integrations list (React Query), shared with the panels and dialogs.
  const { integrations, loading, error: integrationsError } = useIntegrations()
  const tools = integrations as AvailableTool[]

  // Surface view: the browse grid or the all-credentials overview. URL-driven
  // (?view=credentials) so redirected legacy credential URLs, deep links,
  // and back/forward all land on the right view.
  const view: 'browse' | 'credentials' =
    searchParams.get('view') === 'credentials' ? 'credentials' : 'browse'

  const [query, setQuery] = React.useState('')
  const [viewMode, setViewMode] = React.useState<ViewMode>('category')
  // Unified selection: opened from the browse grid, the credentials overview,
  // or the ?tool= deep link — all converge on IntegrationDetail.
  const [selected, setSelected] = React.useState<SelectedIntegration | null>(null)
  const [showAddCredentialDialog, setShowAddCredentialDialog] = React.useState(false)

  // Track if user manually closed the detail view
  const manuallyClosedRef = React.useRef(false)

  const error = integrationsError?.message ?? null

  // Credentials snapshot (same org-keyed cache as the builder and dialogs).
  const credentialsQuery = useCredentials()
  const toolGroups = React.useMemo<Record<string, IntegrationGroup>>(
    () => credentialsQuery.credentials?.integrations ?? {},
    [credentialsQuery.credentials]
  )
  const credentialsError = credentialsQuery.error
    ? getErrorMessage(credentialsQuery.error, 'An error occurred')
    : null

  const filteredToolGroups = React.useMemo(() => {
    const groups = Object.values(toolGroups)
    if (!query.trim()) return groups
    const q = query.toLowerCase()
    return groups.filter(
      (group) =>
        group.integration_name.toLowerCase().includes(q) ||
        group.credentials.some(
          (cred) =>
            cred.display_name.toLowerCase().includes(q) ||
            cred.auth_type.toLowerCase().includes(q)
        )
    )
  }, [query, toolGroups])

  const selectedFallbackTool = React.useMemo(
    () => (selected ? tools.find((t) => t.name === selected.name) ?? null : null),
    [tools, selected]
  )

  // Check URL for tool parameter (from Add Credential button)
  React.useEffect(() => {
    const toolParam = searchParams.get('tool')
    if (toolParam && tools.length > 0 && !selected && !manuallyClosedRef.current) {
      const tool = tools.find(t => t.name.toLowerCase() === toolParam.toLowerCase())
      if (tool) {
        setSelected({ name: tool.name, type: tool.integration_type })
      }
    }
    // Reset manually closed flag when tool param is removed
    if (!toolParam) {
      manuallyClosedRef.current = false
    }
  }, [searchParams, tools, selected])

  // Clear a stranded selection when the org changes (the queries themselves
  // re-key + refetch via their org-scoped hooks).
  React.useEffect(() => {
    const onOrgChange = () => {
      setSelected(null)
      manuallyClosedRef.current = true
    }
    window.addEventListener('organization-changed', onOrgChange)
    window.addEventListener('organization-cleared', onOrgChange)
    return () => {
      window.removeEventListener('organization-changed', onOrgChange)
      window.removeEventListener('organization-cleared', onOrgChange)
    }
  }, [])

  // Panel-driven category filter (?category= from the Tools panel)
  const categoryParam = searchParams.get('category')

  // Selecting a category (or All) in the panel exits an open inline detail
  // and returns to the filtered grid (QA ruling). Skip the mount run so a
  // deep-linked ?tool&category still opens the detail.
  const prevCategoryRef = React.useRef<string | null | undefined>(undefined)
  React.useEffect(() => {
    if (prevCategoryRef.current !== undefined && prevCategoryRef.current !== categoryParam) {
      setSelected(null)
      manuallyClosedRef.current = true
    }
    prevCategoryRef.current = categoryParam
  }, [categoryParam])
  const categoryFiltered = React.useMemo(() => {
    if (!categoryParam) return tools
    return tools.filter(t => (t.categories?.[0] || 'Other') === categoryParam)
  }, [tools, categoryParam])

  const filtered = React.useMemo(() => {
    if (!query) return categoryFiltered
    const q = query.toLowerCase()
    return categoryFiltered.filter(t =>
      t.display_name.toLowerCase().includes(q) ||
      t.name.toLowerCase().includes(q) ||
      t.description?.toLowerCase().includes(q) ||
      (t.categories || []).some(c => c.toLowerCase().includes(q))
    )
  }, [categoryFiltered, query])

  // Group tools by their first category (categories[0])
  const groupedByCategory = React.useMemo(() => {
    const groups: Record<string, AvailableTool[]> = {}

    categoryFiltered.forEach(tool => {
      const category = tool.categories?.[0] || 'Other'
      if (!groups[category]) {
        groups[category] = []
      }
      groups[category].push(tool)
    })

    // Sort categories alphabetically, but put "Other" at the end
    const sortedCategories = Object.keys(groups).sort((a, b) => {
      if (a === 'Other') return 1
      if (b === 'Other') return -1
      return a.localeCompare(b)
    })

    return { groups, sortedCategories }
  }, [categoryFiltered])


  const getAuthTypeColor = (authType: string) => {
    switch (authType) {
      case 'oauth2':
        return 'bg-muted text-muted-foreground border border-fill-2'
      case 'bearer_token':
        return 'bg-muted text-muted-foreground border border-fill-2'
      case 'api_key':
        return 'bg-muted text-muted-foreground border border-fill-2'
      default:
        return 'bg-muted text-muted-foreground border border-fill-2'
    }
  }

  const handleSelectTool = (tool: AvailableTool) => {
    track('browse_integration_clicked', { integration_name: tool.name })
    setSelected({ name: tool.name, type: tool.integration_type })
  }

  const handleSelectGroup = (group: IntegrationGroup) => {
    track('credential_integration_opened', { integration_name: group.integration_name })
    setSelected({ name: group.integration_name, type: group.integration_type })
  }

  const handleCloseDetail = React.useCallback(() => {
    // Mark as manually closed to prevent useEffect from reopening
    manuallyClosedRef.current = true
    setSelected(null)
    // Remove tool parameter from URL
    const newParams = new URLSearchParams(searchParams.toString())
    newParams.delete('tool')
    const newSearch = newParams.toString()
    router.push(`?${newSearch}`, { scroll: false })
  }, [router, searchParams])

  const handleViewChange = (next: string) => {
    if (next === view) return
    setQuery('')
    const newParams = new URLSearchParams(searchParams.toString())
    if (next === 'credentials') newParams.set('view', 'credentials')
    else newParams.delete('view')
    router.replace(`?${newParams.toString()}`, { scroll: false })
  }

  const handleAddCredential = () => {
    track('credentials_add_clicked')
    setShowAddCredentialDialog(true)
  }

  return (
    <>
      <HeadBar
        label="Integrations"
        showPanelButton
        right={
          !selected ? (
            <Button
              type="button"
              variant="outline"
              onClick={handleAddCredential}
              className="gap-1.5 text-xs shrink-0 self-start sm:self-auto"
            >
              <Plus size={14} strokeWidth={2} aria-hidden="true" />
              Add credential
            </Button>
          ) : undefined
        }
      />
      <div className="relative min-h-0 flex-1 flex flex-col overflow-hidden">
      {!selected ? (
        <>
          {/* Fixed Header Section — pt clears the HeadBar separator; the
              tighter pb closes up the gap to the cards grid (QA 2026-07-18). */}
          <div className="flex-shrink-0 px-4 sm:px-6 pt-3 sm:pt-4 pb-2 sm:pb-3 space-y-4 sm:space-y-6 overflow-hidden">
            {/* View switch, search & per-view controls */}
            <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 sm:gap-4 w-full min-w-0">
              <div className="flex items-center gap-2 sm:gap-3 flex-1 min-w-0">
                <SegmentedControl
                  value={view}
                  onValueChange={handleViewChange}
                  size="sm"
                  aria-label="Integrations view"
                  className="shrink-0"
                  options={[
                    { value: 'browse', label: 'Browse' },
                    { value: 'credentials', label: 'Credentials' },
                  ]}
                />
                <div className="flex-1 sm:flex-initial sm:w-64 sm:shrink min-w-0 relative">
                  <Search className="absolute left-3 top-1/2 -translate-y-1/2 text-(--field-placeholder)" size={14} strokeWidth={1.5} aria-hidden="true" />
                  <Input
                    type="search"
                    name={view === 'browse' ? 'integrationSearch' : 'credentialSearch'}
                    autoComplete="off"
                    spellCheck={false}
                    aria-label={view === 'browse' ? 'Search integrations' : 'Search credentials'}
                    placeholder={view === 'browse' ? 'Search Integrations…' : 'Search…'}
                    value={query}
                    onChange={(e) => setQuery(e.target.value)}
                    className="border border-(--field-border) hover:border-(--field-border) focus-visible:border-(--border-strong) bg-(--field-bg) text-sm text-foreground placeholder:text-(--field-placeholder) placeholder:text-xs px-3 py-2 pl-10 rounded-md h-9 sm:h-10 w-full"
                  />
                </div>
              </div>
              {view === 'browse' ? (
                <div className="flex flex-col items-end gap-1 shrink-0 ml-auto">
                  {/* View Mode Toggle */}
                  <div className="flex items-center rounded-md border border-fill-2 p-0.5 shrink-0" role="group" aria-label="View mode">
                    <button
                      type="button"
                      onClick={() => setViewMode('grid')}
                      aria-label="Grid view"
                      aria-pressed={viewMode === 'grid'}
                      className={cn(
                        'p-1.5 rounded transition-colors focus-visible:bg-fill-2',
                        viewMode === 'grid' ? 'bg-primary/10 text-primary' : 'text-muted-foreground hover:text-foreground focus-visible:text-foreground'
                      )}
                      title="Grid View"
                    >
                      <Grid3X3 size={14} strokeWidth={1.5} aria-hidden="true" />
                    </button>
                    <button
                      type="button"
                      onClick={() => setViewMode('category')}
                      aria-label="Category view"
                      aria-pressed={viewMode === 'category'}
                      className={cn(
                        'p-1.5 rounded transition-colors focus-visible:bg-fill-2',
                        viewMode === 'category' ? 'bg-primary/10 text-primary' : 'text-muted-foreground hover:text-foreground focus-visible:text-foreground'
                      )}
                      title="Category View"
                    >
                      <LayoutGrid size={14} strokeWidth={1.5} aria-hidden="true" />
                    </button>
                    <button
                      type="button"
                      onClick={() => setViewMode('list')}
                      aria-label="List view"
                      aria-pressed={viewMode === 'list'}
                      className={cn(
                        'p-1.5 rounded transition-colors focus-visible:bg-fill-2',
                        viewMode === 'list' ? 'bg-primary/10 text-primary' : 'text-muted-foreground hover:text-foreground focus-visible:text-foreground'
                      )}
                      title="List View"
                    >
                      <List size={14} strokeWidth={1.5} aria-hidden="true" />
                    </button>
                  </div>
                  <div className="text-xs text-muted-foreground">
                    {query ? filtered.length : tools.length} integrations
                  </div>
                </div>
              ) : (
                <div className="text-xs text-muted-foreground shrink-0 ml-auto">
                  {query ? filteredToolGroups.length : Object.keys(toolGroups).length} Integrations
                </div>
              )}
            </div>
          </div>

          {view === 'credentials' ? (
            <div className="flex-1 min-h-0 overflow-y-auto px-1.5 sm:px-2 py-1.5 sm:py-2 pb-2 sm:pb-3">
              <CredentialsOverview
                groups={filteredToolGroups}
                hasAnyGroups={Object.keys(toolGroups).length > 0}
                loading={credentialsQuery.isLoading}
                error={credentialsError}
                query={query}
                onRetry={() => void credentialsQuery.refetch()}
                onClearQuery={() => setQuery('')}
                onSelectIntegration={handleSelectGroup}
                onAddCredential={handleAddCredential}
              />
            </div>
          ) : loading ? (
            <div className="flex-1 min-h-0 overflow-y-auto px-4 sm:px-6 pt-2">
              <AnimatedGrid columns={{ default: 1, sm: 2, lg: 3 }} gap={4}>
                {Array.from({ length: 6 }).map((_, i) => (
                  <AnimatedGridItem key={i} index={i}>
                    <SkeletonCard />
                  </AnimatedGridItem>
                ))}
              </AnimatedGrid>
            </div>
          ) : error ? (
            <div className="flex-1 min-h-0 overflow-y-auto px-4 sm:px-6 pt-2">
              <div className="text-xs sm:text-sm font-mono text-(--status-danger-1)">{error}</div>
            </div>
          ) : filtered.length === 0 ? (
            <div className="flex-1 min-h-0 overflow-y-auto px-4 sm:px-6 pt-2">
              <div className="text-xs sm:text-sm text-muted-foreground">No tools found</div>
            </div>
          ) : viewMode === 'list' ? (
            // List view
            <ListView
              tools={query ? filtered : tools}
              onSelectTool={handleSelectTool}
              getAuthTypeColor={getAuthTypeColor}
            />
          ) : viewMode === 'grid' || query ? (
            // Grid view (flat) or when searching
            <VirtualToolGrid
              tools={query ? filtered : tools}
              onSelectTool={handleSelectTool}
              getAuthTypeColor={getAuthTypeColor}
            />
          ) : (
            // Category view (default when not searching)
            <CategoryGrid
              groups={groupedByCategory.groups}
              sortedCategories={groupedByCategory.sortedCategories}
              onSelectTool={handleSelectTool}
              getAuthTypeColor={getAuthTypeColor}
            />
          )}
        </>
      ) : (
        <div className="flex-1 min-h-0 overflow-y-auto px-1.5 sm:px-2 py-1.5 sm:py-2 pb-2 sm:pb-3">
          <IntegrationDetail
            integrationName={selected.name}
            integrationType={selected.type}
            fallbackTool={selectedFallbackTool}
            onBack={handleCloseDetail}
          />
        </div>
      )}

      <AddCredentialDialog
        open={showAddCredentialDialog}
        onOpenChange={setShowAddCredentialDialog}
        onSuccess={() => {
          invalidateCredentials()
          setShowAddCredentialDialog(false)
        }}
      />
      </div>
    </>
  )
}
