// Modified for the self-hosted version of ModuleX.
"use client"

import { StatCard } from '@/components/analytics/stat-card'
import { Button } from '@/components/ui/button'
import { Checkbox } from '@/components/ui/checkbox'
import {
    DropdownMenu,
    DropdownMenuContent,
    DropdownMenuItem,
    DropdownMenuLabel,
    DropdownMenuSeparator,
    DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu'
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
import { ArrowUpDown, MoreHorizontal, RefreshCw } from 'lucide-react'
import { motion } from 'motion/react'
import * as React from 'react'
import { useIsMobile } from '@/hooks/use-mobile'
import { useAnalyticsOverview, useInvalidateDashboard, CredentialUsageLog } from '@/hooks/use-dashboard-query'

function getRelativeDateWithTime(dateString: string): string {
  const date = new Date(dateString)
  const now = new Date()

  // Reset time to start of day for comparison
  const today = new Date(now.getFullYear(), now.getMonth(), now.getDate())
  const targetDate = new Date(date.getFullYear(), date.getMonth(), date.getDate())

  const diffTime = targetDate.getTime() - today.getTime()
  const diffDays = Math.ceil(diffTime / (1000 * 60 * 60 * 24))

  // Format time
  const timeStr = new Intl.DateTimeFormat(undefined, {
    hour: 'numeric',
    minute: '2-digit',
    hour12: true
  }).format(date)

  // Get day name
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

export function OverviewPanel() {
  const isMobile = useIsMobile()
  const [limit] = React.useState(20)
  const [offset, setOffset] = React.useState(0)

  // React Query for analytics data
  const { data: response, isLoading: loading, isError, error, refetch, isFetching } = useAnalyticsOverview({ limit, offset })
  const { invalidateAnalytics } = useInvalidateDashboard()

  const data = response?.data?.overview ?? null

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
        auth_type: false,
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
      setOffset(0)
      invalidateAnalytics()
    }
    const onOrgCleared = () => {
      setOffset(0)
    }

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
  // cap, 0 = limit reached, null = unlimited — never default to a wrong number.

  // Get reset date

  // Define columns
  const columns: ColumnDef<CredentialUsageLog>[] = React.useMemo(() => [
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
      size: 180,
    },
    {
      accessorKey: "integration_name",
      header: "Integration",
      cell: ({ row }) => <div className="font-mono truncate table-cell-integration" title={row.getValue("integration_name")}>{row.getValue("integration_name")}</div>,
      size: 120,
    },
    {
      accessorKey: "service_name",
      header: "Service",
      cell: ({ row }) => <div className="font-mono truncate table-cell-service" title={row.getValue("service_name")}>{row.getValue("service_name")}</div>,
      size: 120,
    },
    {
      accessorKey: "auth_type",
      header: "Auth Type",
      cell: ({ row }) => <div className="font-mono truncate table-cell-auth" title={row.getValue("auth_type")}>{row.getValue("auth_type")}</div>,
      size: 100,
    },
    {
      accessorKey: "credential_display_name",
      header: "Credential",
      cell: ({ row }) => <div className="font-mono truncate table-cell-credential" title={row.getValue("credential_display_name")}>{row.getValue("credential_display_name")}</div>,
      size: 120,
    },
    {
      accessorKey: "executed_at",
      header: "Executed At",
      cell: ({ row }) => {
        const time = row.getValue("executed_at") as string | null
        const formatted = time ? new Date(time).toLocaleString() : '-'
        return <div className="font-mono truncate table-cell-datetime" title={formatted}>{formatted}</div>
      },
      size: 180,
    },
    {
      accessorKey: "success",
      header: "Status",
      cell: ({ row }) => {
        const success = row.getValue("success") as boolean
        return (
          <div className={cn('font-mono whitespace-nowrap', success ? statusTextClass.success : statusTextClass.error)}>
            {success ? 'Success' : 'Failed'}
          </div>
        )
      },
      size: 80,
    },
    {
      id: "actions",
      enableHiding: false,
      cell: ({ row }) => {
        const log = row.original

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
                onClick={() => navigator.clipboard.writeText(log.user_email)}
              >
                Copy user email
              </DropdownMenuItem>
              <DropdownMenuSeparator />
              <DropdownMenuItem>View details</DropdownMenuItem>
              <DropdownMenuItem>Export log</DropdownMenuItem>
            </DropdownMenuContent>
          </DropdownMenu>
        )
      },
    },
  ], [])

  // Memoize table data to prevent re-initialization
  const tableData = React.useMemo(() => data?.credential_usage_logs ?? [], [data?.credential_usage_logs])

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
              <h2 className="text-sm font-medium">Overview</h2>
              <p className="text-xs text-muted-foreground mt-1">Organization analytics summary</p>
            </div>
          </div>
          <Button
            size="sm"
            variant="ghost"
            onClick={() => refetch()}
            disabled={isFetching}
            className="border border-(--border-subtle) transition-colors duration-300 h-9 px-3 text-xs sm:h-8 lg:h-7 lg:px-2.5 lg:text-xs xl:h-8 xl:px-3 xl:text-xs bg-card hover:bg-fill-2"
          >
            <RefreshCw size={12} strokeWidth={1.5} className={cn('mr-1', isFetching && 'motion-safe:animate-spin')} />
            Refresh
          </Button>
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
            <div className="rounded-lg border border-border bg-card p-6">
              <SkeletonTable rows={8} columns={7} />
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
          title="Failed to load overview"
          description={(error as Error)?.message}
          onRetry={() => refetch()}
        />
      ) : (
        <div className="flex flex-col space-y-2 sm:space-y-2.5 xl:space-y-4 flex-1 min-h-0">


          {/* Organization Stats */}
          <motion.div
            className="w-full shrink-0"
            initial={{ opacity: 0 }}
            animate={{ opacity: 1 }}
            transition={{ duration: 0.2 }}
          >
            <div className="grid grid-cols-2 sm:grid-cols-3 gap-2 sm:gap-2.5">
              <StatCard
                label="Active Members"
                value={data?.active_member_count ?? 0}
              />
              <StatCard
                label="Integrations"
                value={integrationsRatio}
                subtitle={`${integrationsPct}% configured`}
                variant="ratio"
              />
              <StatCard
                label="Credentials"
                value={data?.total_credentials_count ?? 0}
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
                          No logs.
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
