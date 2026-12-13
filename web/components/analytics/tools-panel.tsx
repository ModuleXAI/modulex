// Modified for the self-hosted version of ModuleX.
"use client"

import { StatCard } from '@/components/analytics/stat-card'
import { Button } from '@/components/ui/button'
import { Checkbox } from '@/components/ui/checkbox'
import { ToolLogo } from '@/components/ui/tool-logo'
import { useResolvedTheme } from '@/components/ui/icons'
import {
    DropdownMenu,
    DropdownMenuCheckboxItem,
    DropdownMenuContent,
    DropdownMenuItem,
    DropdownMenuLabel,
    DropdownMenuSeparator,
    DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu'
import { Input } from '@/components/ui/input'
import { Skeleton } from '@/components/ui/skeleton'
import { SkeletonTable } from '@/components/animated/animated-skeleton'
import { QueryErrorState } from '@/components/ui/query-error-state'
import {
    Table,
    TableBody,
    TableCell,
    TableHead,
    TableHeader,
    TableRow,
} from '@/components/ui/table'
import {
    ColumnDef,
    ColumnFiltersState,
    flexRender,
    getCoreRowModel,
    getFilteredRowModel,
    getPaginationRowModel,
    getSortedRowModel,
    SortingState,
    useReactTable,
    VisibilityState,
} from '@tanstack/react-table'
import { statusTextClass } from '@/lib/status-styles'
import { cn } from '@/lib/utils'
import { ArrowUpDown, ChevronDown, MoreHorizontal, RefreshCw } from 'lucide-react'
import { motion } from 'motion/react'
import * as React from 'react'
import { useIsMobile } from '@/hooks/use-mobile'
import { useAnalyticsTools, useInvalidateDashboard, ToolUsageLog } from '@/hooks/use-dashboard-query'

function formatActionName(name: string) {
  if (!name) return '-'
  return name.split('_').map(p => p.charAt(0).toUpperCase() + p.slice(1)).join(' ')
}

function getRelativeDateWithTime(dateString: string): string {
  const date = new Date(dateString)
  const now = new Date()

  const today = new Date(now.getFullYear(), now.getMonth(), now.getDate())
  const targetDate = new Date(date.getFullYear(), date.getMonth(), date.getDate())

  const diffTime = targetDate.getTime() - today.getTime()
  const diffDays = Math.ceil(diffTime / (1000 * 60 * 60 * 24))

  const timeStr = new Intl.DateTimeFormat(undefined, {
    hour: 'numeric',
    minute: '2-digit',
    hour12: true
  }).format(date)

  let dayName: string
  if (diffDays === 0) {
    dayName = 'Today'
  } else if (diffDays === 1) {
    dayName = 'Tomorrow'
  } else if (diffDays === -1) {
    dayName = 'Yesterday'
  } else if (diffDays > 1 && diffDays <= 7) {
    dayName = 'Next ' + new Intl.DateTimeFormat(undefined, { weekday: 'long' }).format(date)
  } else if (diffDays < -1 && diffDays >= -7) {
    dayName = 'Last ' + new Intl.DateTimeFormat(undefined, { weekday: 'long' }).format(date)
  } else {
    dayName = new Intl.DateTimeFormat(undefined, { month: 'short', day: 'numeric' }).format(date)
  }

  return `${dayName}, ${timeStr}`
}

export function ToolsPanel() {
  const isMobile = useIsMobile()
  const theme = useResolvedTheme()
  const [period, setPeriod] = React.useState<'24h' | '7d' | '30d' | '90d'>('7d')

  // React Query for tools analytics data
  const { data: response, isLoading: loading, isError, error, refetch, isFetching } = useAnalyticsTools({ period })
  const { invalidateAnalytics } = useInvalidateDashboard()

  const data = response?.data ?? null

  // Table state
  const [sorting, setSorting] = React.useState<SortingState>([])
  const [columnFilters, setColumnFilters] = React.useState<ColumnFiltersState>([])
  const [columnVisibility, setColumnVisibility] = React.useState<VisibilityState>({})
  const [rowSelection, setRowSelection] = React.useState({})

  // Hide some columns on mobile
  React.useEffect(() => {
    if (isMobile) {
      setColumnVisibility({
        select: false,
        credential_display_name: false,
        executed_at: false,
      })
    } else {
      setColumnVisibility({})
    }
  }, [isMobile])

  // Listen for organization changes
  React.useEffect(() => {
    const onOrgChanged = () => {
      invalidateAnalytics()
    }
    const onOrgCleared = () => {}

    window.addEventListener('organization-changed', onOrgChanged)
    window.addEventListener('organization-cleared', onOrgCleared)

    return () => {
      window.removeEventListener('organization-changed', onOrgChanged)
      window.removeEventListener('organization-cleared', onOrgCleared)
    }
  }, [invalidateAnalytics])

  const totalIntegrations = data?.total_integrations_count ?? 0
  const configuredIntegrations = data?.configured_integrations_count ?? 0
  const integrationsRatio = totalIntegrations > 0 ? `${configuredIntegrations}/${totalIntegrations}` : `${configuredIntegrations}/0`
  const integrationsPct = totalIntegrations > 0 ? Math.round((configuredIntegrations / totalIntegrations) * 100) : 0

  // Define columns
  const columns: ColumnDef<ToolUsageLog>[] = React.useMemo(() => [
    {
      id: "select",
      header: ({ table }) => (
        <Checkbox
          checked={
            table.getIsAllPageRowsSelected() ||
            (table.getIsSomePageRowsSelected() && "indeterminate")
          }
          onCheckedChange={(value) => table.toggleAllPageRowsSelected(!!value)}
          aria-label="Select all"
        />
      ),
      cell: ({ row }) => (
        <Checkbox
          checked={row.getIsSelected()}
          onCheckedChange={(value) => row.toggleSelected(!!value)}
          aria-label="Select row"
        />
      ),
      enableSorting: false,
      enableHiding: false,
    },
    {
      accessorKey: "user_email",
      header: ({ column }) => {
        return (
          <Button
            variant="ghost"
            onClick={() => column.toggleSorting(column.getIsSorted() === "asc")}
            className="h-auto p-0 text-xs font-medium text-muted-foreground hover:bg-transparent hover:text-foreground"
          >
            User
            <ArrowUpDown className="ml-1.5" size={14} strokeWidth={1.5} />
          </Button>
        )
      },
      cell: ({ row }) => <div className="lowercase font-mono truncate table-cell-user" title={row.getValue("user_email")}>{row.getValue("user_email")}</div>,
      size: 200,
    },
    {
      accessorKey: "integration_name",
      header: "Integration",
      cell: ({ row }) => <div className="font-mono truncate table-cell-integration" title={row.getValue("integration_name")}>{row.getValue("integration_name")}</div>,
      size: 120,
    },
    {
      accessorKey: "action_name",
      header: "Action",
      cell: ({ row }) => {
        const formatted = formatActionName(row.getValue("action_name"))
        return <div className="font-mono truncate table-cell-action" title={formatted}>{formatted}</div>
      },
      size: 140,
    },
    {
      accessorKey: "credential_display_name",
      header: "Credential",
      cell: ({ row }) => {
        const credential = row.getValue("credential_display_name") as string | null
        return <div className="font-mono table-cell-credential" title={credential || '-'}>{credential || '-'}</div>
      },
      size: 120,
    },
    {
      accessorKey: "executed_at",
      header: "Executed At",
      cell: ({ row }) => {
        const time = row.getValue("executed_at") as string | null
        const formatted = time ? new Intl.DateTimeFormat(undefined, { dateStyle: 'medium', timeStyle: 'short' }).format(new Date(time)) : '-'
        return <div className="font-mono truncate table-cell-datetime tabular-nums" title={formatted}>{formatted}</div>
      },
      size: 180,
    },
    {
      accessorKey: "status",
      header: "Status",
      cell: ({ row }) => {
        const status = (row.getValue("status") as string || '').toLowerCase()
        return (
          <div className={cn('font-mono whitespace-nowrap', status === 'success' ? statusTextClass.success : statusTextClass.error)}>
            {status === 'success' ? 'Success' : status === 'failed' ? 'Failed' : status || '-'}
          </div>
        )
      },
      size: 80,
    },
    {
      id: "actions",
      enableHiding: false,
      cell: ({ row }) => {
        const usage = row.original

        return (
          <DropdownMenu>
            <DropdownMenuTrigger asChild>
              <Button type="button" variant="ghost" aria-label="Row actions" className="h-8 w-8 p-0">
                <span className="sr-only">Open menu</span>
                <MoreHorizontal size={14} strokeWidth={1.5} aria-hidden="true" />
              </Button>
            </DropdownMenuTrigger>
            <DropdownMenuContent align="end">
              <DropdownMenuLabel>Actions</DropdownMenuLabel>
              <DropdownMenuItem
                onClick={() => navigator.clipboard.writeText(usage.user_email)}
              >
                Copy user email
              </DropdownMenuItem>
              <DropdownMenuSeparator />
              <DropdownMenuItem>View details</DropdownMenuItem>
              <DropdownMenuItem>Export data</DropdownMenuItem>
            </DropdownMenuContent>
          </DropdownMenu>
        )
      },
    },
  ], [])

  // Memoize table data to prevent re-initialization
  const tableData = React.useMemo(() => data?.tool_usages ?? [], [data?.tool_usages])

  const table = useReactTable({
    data: tableData,
    columns,
    onSortingChange: setSorting,
    onColumnFiltersChange: setColumnFilters,
    getCoreRowModel: getCoreRowModel(),
    getPaginationRowModel: getPaginationRowModel(),
    getSortedRowModel: getSortedRowModel(),
    getFilteredRowModel: getFilteredRowModel(),
    onColumnVisibilityChange: setColumnVisibility,
    onRowSelectionChange: setRowSelection,
    state: {
      sorting,
      columnFilters,
      columnVisibility,
      rowSelection,
    },
  })

  return (
    <div className="relative w-full px-3 sm:px-4 md:px-4 lg:px-5 xl:px-6 py-2 flex flex-col gap-2 sm:gap-3 lg:gap-2.5 xl:gap-4 max-w-[1920px] mx-auto h-full min-h-0">
      <div className="flex-shrink-0">
        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 sm:gap-4">
          <div className="flex items-center gap-3">
            <div className="w-1.5 h-1.5 rounded-full bg-primary" />
            <div>
              <h2 className="text-sm font-medium">Tools</h2>
              <p className="text-xs text-muted-foreground mt-1">Tool usage and performance analytics</p>
            </div>
          </div>
          <div className="flex items-center gap-2">
            {(['24h','7d','30d','90d'] as const).map(p => (
              <Button
                key={p}
                size="sm"
                variant="ghost"
                className={cn(
                  'border border-(--border-subtle) transition-colors duration-300 h-9 px-3 text-xs sm:h-8 lg:h-7 lg:px-2.5 lg:text-xs xl:h-8 xl:px-3 xl:text-xs',
                  period === p
                    ? 'border-border bg-fill-1'
                    : 'bg-card hover:bg-fill-2'
                )}
                onClick={() => setPeriod(p)}
              >
                {p}
              </Button>
            ))}
            <Button
              size="sm"
              variant="ghost"
              onClick={() => refetch()}
              disabled={isFetching}
              className="border border-(--border-subtle) transition-colors duration-300 h-9 px-3 text-xs sm:h-8 lg:h-7 lg:px-2.5 lg:text-xs xl:h-8 xl:px-3 xl:text-xs bg-card hover:bg-fill-2"
            >
              <RefreshCw className={cn('mr-1', isFetching && 'motion-safe:animate-spin')} size={14} strokeWidth={1.5} />
              Refresh
            </Button>
          </div>
        </div>
      </div>

      {loading ? (
        <div>
          <div className="grid grid-cols-1 lg:grid-cols-3 gap-2 sm:gap-3 lg:gap-2.5 xl:gap-4">
            <div className="lg:col-span-2 rounded-lg border border-border bg-card p-2.5 sm:p-3 lg:p-3 xl:p-4">
              <div className="flex items-center gap-4 sm:gap-6">
                <Skeleton className="h-18 w-18 rounded-full" />
                <div>
                  <Skeleton className="h-3 w-28" />
                  <div className="mt-2"><Skeleton className="h-4 w-24" /></div>
                </div>
              </div>
              <div className="my-6"><Skeleton className="h-px w-full" /></div>
              <div className="grid grid-cols-1 sm:grid-cols-3 gap-2 sm:gap-3 lg:gap-2.5 xl:gap-4">
                <div className="rounded-lg border border-border bg-card p-2.5 sm:p-3 lg:p-3 xl:p-4"><Skeleton className="h-6 w-28" /><div className="mt-2"><Skeleton className="h-6 w-20" /></div></div>
                <div className="rounded-lg border border-border bg-card p-2.5 sm:p-3 lg:p-3 xl:p-4"><Skeleton className="h-6 w-32" /><div className="mt-2"><Skeleton className="h-6 w-24" /></div></div>
                <div className="rounded-lg border border-border bg-card p-2.5 sm:p-3 lg:p-3 xl:p-4"><Skeleton className="h-6 w-36" /><div className="mt-2"><Skeleton className="h-6 w-28" /></div></div>
              </div>
            </div>
            <div className="rounded-lg border border-border bg-card p-2.5 sm:p-3 lg:p-3 xl:p-4">
              <Skeleton className="h-4 w-28 mb-3" />
              <Skeleton className="h-5 w-48" />
              <div className="my-4"><Skeleton className="h-px w-full" /></div>
              <Skeleton className="h-4 w-28 mb-3" />
              <Skeleton className="h-5 w-60" />
            </div>
          </div>
          <div className="w-full flex flex-col gap-2 sm:gap-3 lg:gap-2.5 xl:gap-4">
            <div className="flex items-center gap-3">
              <Skeleton className="h-10 w-full max-w-sm" />
              <Skeleton className="h-10 w-32 ml-auto" />
            </div>
            <div className="rounded-lg border border-border bg-card p-6">
              <SkeletonTable rows={8} columns={6} />
            </div>
            <div className="flex items-center justify-between">
              <Skeleton className="h-4 w-48" />
              <div className="flex gap-2">
                <Skeleton className="h-9 w-20" />
                <Skeleton className="h-9 w-16" />
              </div>
            </div>
          </div>
        </div>
      ) : isError ? (
        <QueryErrorState
          title="Failed to load tool analytics"
          description={(error as Error)?.message}
          onRetry={() => refetch()}
        />
      ) : (
        <div className="flex flex-col space-y-2 sm:space-y-2.5 lg:space-y-2 xl:space-y-3 flex-1 min-h-0">


          {/* Tool Stats */}
          <motion.div
            className="w-full shrink-0"
            initial={{ opacity: 0 }}
            animate={{ opacity: 1 }}
            transition={{ duration: 0.2 }}
          >
            <div className="grid grid-cols-2 sm:grid-cols-4 gap-2 sm:gap-2.5 lg:gap-2 xl:gap-2.5">
              <StatCard
                label="Total Execs"
                value={data?.total_tool_executions ?? 0}
                subtitle="All time"
              />
              <StatCard
                label="Month Execs"
                value={data?.current_month_total_tool_executions ?? 0}
                subtitle="This month"
              />
              <StatCard
                label="Integrated Tools"
                value={integrationsRatio}
                subtitle={`${integrationsPct}% configured`}
                variant="ratio"
              />
              <StatCard
                label="Most Used"
                value={
                  (() => {
                    const mostUsed = data?.most_used_action
                    if (!mostUsed) return '-'
                    return (
                      <div className="space-y-1">
                        <div className="flex items-center gap-1.5">
                          <ToolLogo
                            toolName={mostUsed.integration_name}
                            alt={mostUsed.integration_name}
                            size="sm"
                            rounded={true}
                            className="tool-logo"
                          />
                          <div className="text-xs sm:text-xs font-semibold text-foreground truncate">
                            {mostUsed.integration_name}
                          </div>
                        </div>
                        <div className="text-xs text-muted-foreground truncate">
                          {formatActionName(mostUsed.action_name)}
                        </div>
                      </div>
                    )
                  })()
                }
              />
            </div>
          </motion.div>

          {/* Table with TanStack React Table */}
          <motion.div
            className="w-full flex flex-col gap-2 sm:gap-3 lg:gap-2.5 xl:gap-4 flex-1 min-h-0"
            initial={{ opacity: 0 }}
            animate={{ opacity: 1 }}
            transition={{ duration: 0.2 }}
          >
            <div className="flex flex-col sm:flex-row items-stretch sm:items-center gap-2 sm:gap-3 shrink-0">
              <Input
                type="search"
                name="toolFilter"
                autoComplete="off"
                spellCheck={false}
                aria-label="Filter tool analytics by user email"
                placeholder="Filter…"
                value={(table.getColumn("user_email")?.getFilterValue() as string) ?? ""}
                onChange={(event) =>
                  table.getColumn("user_email")?.setFilterValue(event.target.value)
                }
                className="flex-1 sm:max-w-sm border border-(--field-border) hover:border-(--field-border) focus-visible:border-(--border-strong) bg-(--field-bg) placeholder:text-(--field-placeholder) rounded-lg px-3 py-2 w-300 h-9 sm:h-8 lg:h-7 xl:h-8 text-xs lg:text-xs xl:text-xs"
              />
              <DropdownMenu>
                <DropdownMenuTrigger asChild>
                  <Button variant="outline" className="sm:ml-auto h-9 sm:h-8 lg:h-7 xl:h-8 text-xs lg:text-xs xl:text-xs px-3 lg:px-2.5 xl:px-3">
                    Columns <ChevronDown className="ml-2" size={12} strokeWidth={1.5} />
                  </Button>
                </DropdownMenuTrigger>
                <DropdownMenuContent align="end">
                  {table
                    .getAllColumns()
                    .filter((column) => column.getCanHide())
                    .map((column) => {
                      return (
                        <DropdownMenuCheckboxItem
                          key={column.id}
                          className="capitalize"
                          checked={column.getIsVisible()}
                          onCheckedChange={(value) =>
                            column.toggleVisibility(!!value)
                          }
                        >
                          {column.id}
                        </DropdownMenuCheckboxItem>
                      )
                    })}
                </DropdownMenuContent>
              </DropdownMenu>
            </div>

            <div className="rounded-lg border border-border bg-card overflow-hidden flex flex-col flex-1 min-h-0">
              <div className="flex-1 min-h-0 overflow-y-auto scrollbar-thin">
                <Table className="min-w-[320px] sm:min-w-[640px] text-sm">
                  <TableHeader>
                    {table.getHeaderGroups().map((headerGroup) => (
                      <TableRow key={headerGroup.id} className="border-border hover:bg-transparent">
                        {headerGroup.headers.map((header) => (
                          <TableHead key={header.id} className="h-9 px-3">
                            {header.isPlaceholder
                              ? null
                              : flexRender(
                                  header.column.columnDef.header,
                                  header.getContext()
                                )}
                          </TableHead>
                        ))}
                      </TableRow>
                    ))}
                  </TableHeader>
                  <TableBody>
                    {table.getRowModel().rows?.length ? (
                      table.getRowModel().rows.map((row) => (
                        <TableRow
                          key={row.id}
                          data-state={row.getIsSelected() && "selected"}
                          className="h-10 border-border hover:bg-fill-2"
                        >
                          {row.getVisibleCells().map((cell) => (
                            <TableCell key={cell.id} className="px-3 py-2">
                              {flexRender(
                                cell.column.columnDef.cell,
                                cell.getContext()
                              )}
                            </TableCell>
                          ))}
                        </TableRow>
                      ))
                    ) : (
                      <TableRow className="border-border hover:bg-transparent">
                        <TableCell
                          colSpan={columns.length}
                          className="h-24 px-3 text-center text-muted-foreground"
                        >
                          No actions found for this period.
                        </TableCell>
                      </TableRow>
                    )}
                  </TableBody>
                </Table>
              </div>
            </div>

            <div className="flex flex-col sm:flex-row items-stretch sm:items-center justify-between gap-2 sm:gap-4 pt-1 shrink-0">
              <div className="text-muted-foreground text-xs text-center sm:text-left order-2 sm:order-1">
                {table.getFilteredSelectedRowModel().rows.length} of{" "}
                {table.getFilteredRowModel().rows.length} row(s) selected.
              </div>
              <div className="flex items-center justify-center sm:justify-end gap-2 order-1 sm:order-2">
                <Button
                  variant="outline"
                  size="sm"
                  onClick={() => table.previousPage()}
                  disabled={!table.getCanPreviousPage()}
                  className="h-9 px-3 text-xs sm:h-8 lg:h-7 lg:px-2.5 lg:text-xs xl:h-8 xl:px-3 xl:text-xs"
                >
                  Previous
                </Button>
                <Button
                  variant="outline"
                  size="sm"
                  onClick={() => table.nextPage()}
                  disabled={!table.getCanNextPage()}
                  className="h-9 px-3 text-xs sm:h-8 lg:h-7 lg:px-2.5 lg:text-xs xl:h-8 xl:px-3 xl:text-xs"
                >
                  Next
                </Button>
              </div>
            </div>
          </motion.div>
        </div>
      )}
    </div>
  )
}
