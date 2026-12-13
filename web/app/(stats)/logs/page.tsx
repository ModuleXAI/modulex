// Modified for the self-hosted version of ModuleX.
"use client"

import { getErrorMessage } from '@/lib/utils/get-error-message'
import { Button } from '@/components/ui/button'
import { HeadBar } from '@/components/shell/head-bar'
import { Checkbox } from '@/components/ui/checkbox'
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
import { useIsMobile } from '@/hooks/use-mobile'
import { cn } from '@/lib/utils'
import { ArrowUpDown, ChevronDown, MoreHorizontal } from 'lucide-react'
import { motion } from 'motion/react'
import * as React from 'react'

type LogsResponse = {
  success: boolean
  organization_id: string
  data: {
    logs: LogEntry[]
    total_count: number
    limit: number
    offset: number
    has_next: boolean
    has_previous: boolean
  }
  filters: {
    category: string | null
    operation: string | null
    start_date: string | null
    end_date: string | null
  }
  meta: {
    timestamp: string
  }
}

type LogEntry = {
  id: string
  audit_time: string | null
  category: string
  operation: string
  actor: string
  message: string
  metadata: Record<string, any>
}

import { useQuery, keepPreviousData } from '@tanstack/react-query'
import { useAppOrganization } from '@/hooks/use-app-organization'

export default function Page() {
  const isMobile = useIsMobile()
  const [period, setPeriod] = React.useState<'24h' | '7d' | '30d' | '90d'>('24h')
  const [limit] = React.useState(50)
  const [offset, setOffset] = React.useState(0)
  const { organizationId, isLoading: isOrgLoading } = useAppOrganization()

  // Table state
  const [sorting, setSorting] = React.useState<SortingState>([])
  const [columnFilters, setColumnFilters] = React.useState<ColumnFiltersState>([])
  const [columnVisibility, setColumnVisibility] = React.useState<VisibilityState>({})
  const [rowSelection, setRowSelection] = React.useState({})

  // Mobile column visibility and page size
  React.useEffect(() => {
    if (isMobile) {
      setColumnVisibility({
        select: false,
        category: false,
        message: false,
      })
    } else {
      setColumnVisibility({})
    }
  }, [isMobile])

  // Pagination state
  const [pagination, setPagination] = React.useState({
    pageIndex: 0,
    pageSize: 10,
  })

  // Adjust page size for mobile
  React.useEffect(() => {
    setPagination(prev => ({
      ...prev,
      pageSize: isMobile ? 5 : 10,
    }))
  }, [isMobile])

  // Server snapshot owned by React Query, keyed by org + period + offset so a
  // period or page change re-keys; keepPreviousData keeps the current table visible
  // while the next page loads. SWR posture for warm revisits; the reactive org id
  // re-keys + refetches on org switch.
  const logsQuery = useQuery<LogsResponse>({
    queryKey: ['logs', organizationId, period, limit, offset],
    queryFn: async () => {
      const qs = new URLSearchParams({ period, limit: String(limit), offset: String(offset) })
      if (organizationId) qs.set('organization_id', organizationId)
      const res = await fetch(`/api/logs?${qs.toString()}`, { cache: 'no-store' })
      if (!res.ok) throw new Error(`Failed (${res.status})`)
      return (await res.json()) as LogsResponse
    },
    enabled: !!organizationId,
    staleTime: 30 * 1000,
    gcTime: 10 * 60 * 1000,
    refetchOnMount: true,
    refetchOnWindowFocus: true,
    refetchOnReconnect: true,
    placeholderData: keepPreviousData,
  })
  const resp = logsQuery.data ?? null
  const loading = logsQuery.isLoading || isOrgLoading
  const error = logsQuery.error ? getErrorMessage(logsQuery.error, 'Failed to load') : null

  // Reset pagination to the first page on org switch (the query re-keys + refetches
  // itself via the reactive org id).
  React.useEffect(() => {
    const onOrgChange = () => setOffset(0)
    window.addEventListener('organization-changed', onOrgChange)
    window.addEventListener('organization-cleared', onOrgChange)
    return () => {
      window.removeEventListener('organization-changed', onOrgChange)
      window.removeEventListener('organization-cleared', onOrgChange)
    }
  }, [])

  const logs = resp?.data?.logs ?? []
  const totalCount = resp?.data?.total_count ?? 0

  // Calculate activity rate: current page logs vs total logs
  const activityRate = totalCount > 0 ? Math.min(100, Math.round((logs.length / totalCount) * 100)) : 0

  // Count unique categories and operations
  const uniqueCategories = new Set(logs.map(l => l.category)).size
  const uniqueOperations = new Set(logs.map(l => l.operation)).size

  // Define columns
  const columns: ColumnDef<LogEntry>[] = React.useMemo(() => [
    {
      id: "select",
      size: 40,
      header: ({ table }) => (
        <Checkbox
          checked={
            table.getIsAllPageRowsSelected() ||
            (table.getIsSomePageRowsSelected() && "indeterminate")
          }
          onCheckedChange={(value) => table.toggleAllPageRowsSelected(!!value)}
          aria-label="Select all"
          className="h-4 w-4"
        />
      ),
      cell: ({ row }) => (
        <Checkbox
          checked={row.getIsSelected()}
          onCheckedChange={(value) => row.toggleSelected(!!value)}
          aria-label="Select row"
          className="h-4 w-4"
        />
      ),
      enableSorting: false,
      enableHiding: false,
    },
    {
      accessorKey: "audit_time",
      header: ({ column }) => {
        return (
          <Button
            variant="ghost"
            onClick={() => column.toggleSorting(column.getIsSorted() === "asc")}
            className="h-auto p-0 hover:bg-transparent"
          >
            Time
            <ArrowUpDown className="ml-1 sm:ml-2" size={14} strokeWidth={1.5} />
          </Button>
        )
      },
      cell: ({ row }) => {
        const time = row.getValue("audit_time") as string | null
        return <div className="font-mono text-xs whitespace-nowrap tabular-nums">{time ? new Intl.DateTimeFormat(undefined, { month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit' }).format(new Date(time)) : '-'}</div>
      },
      size: 120,
    },
    {
      accessorKey: "category",
      header: "Category",
      cell: ({ row }) => <div className="font-mono text-xs table-cell-category" title={row.getValue("category")}>{row.getValue("category")}</div>,
      size: 100,
    },
    {
      accessorKey: "operation",
      header: "Operation",
      cell: ({ row }) => {
        const operation = row.getValue("operation") as string
        return <div className="capitalize font-mono text-xs table-cell-operation" title={operation}>{operation}</div>
      },
      size: 120,
    },
    {
      accessorKey: "actor",
      header: "Actor",
      cell: ({ row }) => (
        <div className="lowercase font-mono text-xs table-cell-actor" title={row.getValue("actor")}>{row.getValue("actor")}</div>
      ),
      size: 150,
    },
    {
      accessorKey: "message",
      header: "Message",
      cell: ({ row }) => (
        <div className="font-mono text-xs table-cell-message" title={row.getValue("message")}>{row.getValue("message")}</div>
      ),
      size: 300,
    },
    {
      id: "actions",
      enableHiding: false,
      size: 60,
      cell: ({ row }) => {
        const log = row.original

        return (
          <DropdownMenu>
            <DropdownMenuTrigger asChild>
              <Button type="button" variant="ghost" aria-label="Log actions" className="h-8 w-8 p-0 sm:h-7 sm:w-7 lg:h-6 lg:w-6 xl:h-7 xl:w-7">
                <span className="sr-only">Open menu</span>
                <MoreHorizontal size={14} strokeWidth={1.5} aria-hidden="true" />
              </Button>
            </DropdownMenuTrigger>
            <DropdownMenuContent align="end">
              <DropdownMenuLabel className="text-xs">Actions</DropdownMenuLabel>
              <DropdownMenuItem
                onClick={() => navigator.clipboard.writeText(log.id)}
                className="text-xs"
              >
                Copy log ID
              </DropdownMenuItem>
              <DropdownMenuSeparator />
              <DropdownMenuItem className="text-xs">View details</DropdownMenuItem>
              <DropdownMenuItem className="text-xs">Export log</DropdownMenuItem>
            </DropdownMenuContent>
          </DropdownMenu>
        )
      },
    },
  ], [])

  // Memoize table data to prevent re-initialization
  const tableData = React.useMemo(() => logs, [logs])

  const table = useReactTable({
    data: tableData,
    columns,
    onSortingChange: setSorting,
    onColumnFiltersChange: setColumnFilters,
    onPaginationChange: setPagination,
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
      pagination,
    },
  })

  return (
    <>
      <HeadBar
        label="Logs"
        showPanelButton
        right={
          <div className="flex items-center gap-2 w-full sm:w-auto">
            {(['24h','7d','30d','90d'] as const).map(p => (
              <Button
                key={p}
                size="sm"
                variant="ghost"
                className={cn(
                  'flex-1 sm:flex-none h-9 px-3 text-xs sm:h-8 lg:h-7 lg:px-2.5 xl:h-8 xl:px-3 border border-fill-2 transition-colors duration-300',
                  period === p
                    ? 'bg-fill-1'
                    : 'bg-fill-3 hover:bg-fill-2'
                )}
                onClick={() => { setOffset(0); setPeriod(p) }}
              >
                {p}
              </Button>
            ))}
          </div>
        }
      />
      <div className="min-h-0 flex-1 overflow-y-auto">
    <div className="relative w-full px-3 sm:px-4 md:px-4 lg:px-5 xl:px-6 py-2 flex flex-col gap-3 sm:gap-4 lg:gap-3.5 xl:gap-6 max-w-[1920px] mx-auto">
      <p className="text-xs text-muted-foreground">System and organization events</p>

      {loading ? (
        <div>
          <div className="grid grid-cols-1 lg:grid-cols-3 gap-3 sm:gap-4 lg:gap-3.5 xl:gap-6">
            <div className="lg:col-span-2 rounded-lg bg-card border border-fill-2 p-2 sm:p-2.5 lg:p-2.5 xl:p-3">
              <div className="flex items-center gap-2.5 sm:gap-3 lg:gap-2.5 xl:gap-4">
                <Skeleton className="h-12 w-12 rounded-full flex-shrink-0" />
                <div className="flex-1 min-w-0">
                  <Skeleton className="h-3 w-28" />
                  <div className="mt-1"><Skeleton className="h-3 w-24" /></div>
                </div>
              </div>
              <div className="my-2 sm:my-2.5 lg:my-2 xl:my-3"><Skeleton className="h-px w-full" /></div>
              <div className="grid grid-cols-1 sm:grid-cols-3 gap-2 sm:gap-2.5 lg:gap-2 xl:gap-3">
                <div className="rounded-lg bg-card border border-fill-2 p-2 sm:p-2.5 lg:p-2 xl:p-2.5"><Skeleton className="h-4 w-full" /></div>
                <div className="rounded-lg bg-card border border-fill-2 p-2 sm:p-2.5 lg:p-2 xl:p-2.5"><Skeleton className="h-4 w-full" /></div>
                <div className="rounded-lg bg-card border border-fill-2 p-2 sm:p-2.5 lg:p-2 xl:p-2.5"><Skeleton className="h-4 w-full" /></div>
              </div>
            </div>
            <div className="rounded-lg bg-card border border-fill-2 p-2 sm:p-2.5 lg:p-2.5 xl:p-3">
              <Skeleton className="h-3 w-28 mb-1 sm:mb-1.5" />
              <Skeleton className="h-6 w-32" />
              <div className="my-1.5 sm:my-2 lg:my-1.5 xl:my-2"><Skeleton className="h-px w-full" /></div>
              <Skeleton className="h-3 w-28 mb-1 sm:mb-1.5" />
              <Skeleton className="h-6 w-36" />
            </div>
          </div>
          <div className="w-full flex flex-col gap-3 sm:gap-4 lg:gap-3 xl:gap-4">
            <div className="flex flex-col sm:flex-row items-stretch sm:items-center gap-2 sm:gap-3 lg:gap-2.5 xl:gap-3">
              <Skeleton className="h-9 sm:h-8 lg:h-7 xl:h-8 w-full max-w-sm" />
              <Skeleton className="h-9 sm:h-8 lg:h-7 xl:h-8 w-32 sm:ml-auto" />
            </div>
            <div className="rounded-lg bg-card border border-fill-2 p-2.5 sm:p-3 lg:p-3 xl:p-4">
              <SkeletonTable rows={8} columns={6} />
            </div>
            <div className="flex flex-col sm:flex-row items-stretch sm:items-center justify-between gap-2 sm:gap-3 lg:gap-2.5 xl:gap-3">
              <Skeleton className="h-4 w-48" />
              <div className="flex gap-2">
                <Skeleton className="h-9 lg:h-7 xl:h-9 w-20 flex-1 sm:flex-none" />
                <Skeleton className="h-9 lg:h-7 xl:h-9 w-16 flex-1 sm:flex-none" />
              </div>
            </div>
          </div>
        </div>
      ) : error ? (
        <QueryErrorState
          title="Failed to load logs"
          description={error}
          onRetry={() => logsQuery.refetch()}
        />
      ) : (
        <div className="flex flex-col gap-4 sm:gap-6 lg:gap-4 xl:gap-8">
          {/* Summary cards - hidden on mobile */}
          <motion.div
            className="hidden sm:grid grid-cols-1 lg:grid-cols-3 gap-3 sm:gap-4 lg:gap-3.5 xl:gap-6"
            initial={{ opacity: 0 }}
            animate={{ opacity: 1 }}
            transition={{ duration: 0.2 }}
          >
            {/* Left wide card */}
            <div className="lg:col-span-2 rounded-lg bg-card border border-fill-2 hover:bg-fill-2 transition-colors duration-300 p-2 sm:p-2.5 lg:p-2.5 xl:p-3">
              <div className="flex items-center gap-2.5 sm:gap-3 lg:gap-2.5 xl:gap-4">
                <div className="relative flex-shrink-0" style={{ width: 48, height: 48 }}>
                  <div
                    className="rounded-full"
                    style={{ width: '48px', height: '48px', background: `conic-gradient(hsl(var(--primary)) ${activityRate * 3.6}deg, hsl(var(--border)) ${activityRate * 3.6}deg)` }}
                  />
                  <div className="absolute inset-1 rounded-full bg-card border grid place-items-center">
                    <span className="text-xs text-foreground">{activityRate}%</span>
                  </div>
                </div>
                <div className="flex-1 min-w-0">
                  <div className="text-xs text-muted-foreground">Activity in {period}</div>
                  <div className="mt-0.5 text-xs text-muted-foreground">In current view</div>
                </div>
              </div>
              <div className="border-t my-2 sm:my-2.5 lg:my-2 xl:my-3" />
              <div className="grid grid-cols-1 sm:grid-cols-3 gap-2 sm:gap-2.5 lg:gap-2 xl:gap-3">
                <div className="rounded-md border border-fill-2 bg-fill-3 hover:bg-fill-2 transition-colors duration-300 p-2 sm:p-2.5 lg:p-2 xl:p-2.5">
                  <div className="flex items-center gap-2">
                    <div className="w-1 h-1 rounded-full bg-primary flex-shrink-0" />
                    <div className="text-xs text-muted-foreground">Total Logs (page):</div>
                    <div className="text-sm sm:text-base lg:text-sm xl:text-base font-semibold text-foreground ml-auto">{logs.length}</div>
                  </div>
                </div>
                <div className="rounded-md border border-fill-2 bg-fill-3 hover:bg-fill-2 transition-colors duration-300 p-2 sm:p-2.5 lg:p-2 xl:p-2.5">
                  <div className="flex items-center gap-2">
                    <div className="w-1 h-1 rounded-full bg-primary flex-shrink-0" />
                    <div className="text-xs text-muted-foreground">Categories:</div>
                    <div className="text-sm sm:text-base lg:text-sm xl:text-base font-semibold text-foreground ml-auto">{uniqueCategories}</div>
                  </div>
                </div>
                <div className="rounded-md border border-fill-2 bg-fill-3 hover:bg-fill-2 transition-colors duration-300 p-2 sm:p-2.5 lg:p-2 xl:p-2.5">
                  <div className="flex items-center gap-2">
                    <div className="w-1 h-1 rounded-full bg-primary flex-shrink-0" />
                    <div className="text-xs text-muted-foreground">Operations:</div>
                    <div className="text-sm sm:text-base lg:text-sm xl:text-base font-semibold text-foreground ml-auto">{uniqueOperations}</div>
                  </div>
                </div>
              </div>
            </div>
            {/* Right highlights */}
            <div className="rounded-lg bg-card border border-fill-2 hover:bg-fill-2 transition-colors duration-300 p-2 sm:p-2.5 lg:p-2.5 xl:p-3 flex flex-col gap-2 sm:gap-2.5 lg:gap-2 xl:gap-2.5">
              <div>
                <div className="flex items-center gap-2 mb-1 sm:mb-1.5">
                  <div className="w-1 h-1 rounded-full bg-primary flex-shrink-0" />
                  <div className="text-xs text-muted-foreground">Top Category</div>
                </div>
                <div className="inline-flex items-center rounded px-2 py-1 border text-xs font-mono text-muted-foreground">
                  {(() => {
                    const categories = logs.map(l => l.category)
                    if (!categories.length) return '-'
                    const freq: Record<string, number> = {}
                    for (const c of categories) freq[c] = (freq[c] || 0) + 1
                    const top = Object.entries(freq).sort((a,b) => b[1]-a[1])[0]?.[0]
                    return top || '-'
                  })()}
                </div>
              </div>

              <div className="border-t my-1.5 sm:my-2 lg:my-1.5 xl:my-0" />

              <div>
                <div className="flex items-center gap-2 mb-1 sm:mb-1.5">
                  <div className="w-1 h-1 rounded-full bg-primary flex-shrink-0" />
                  <div className="text-xs text-muted-foreground">Top Operation</div>
                </div>
                <div className="inline-flex items-center rounded px-2 py-1 border text-xs font-mono text-muted-foreground">
                  {(() => {
                    const operations = logs.map(l => l.operation)
                    if (!operations.length) return '-'
                    const freq: Record<string, number> = {}
                    for (const o of operations) freq[o] = (freq[o] || 0) + 1
                    const top = Object.entries(freq).sort((a,b) => b[1]-a[1])[0]?.[0]
                    return top || '-'
                  })()}
                </div>
              </div>
            </div>
          </motion.div>

          {/* Table with TanStack React Table */}
          <motion.div
            className="w-full flex flex-col gap-3 sm:gap-4 lg:gap-3 xl:gap-4"
            initial={{ opacity: 0 }}
            animate={{ opacity: 1 }}
            transition={{ duration: 0.2 }}
          >
            <div className="flex flex-col sm:flex-row items-stretch sm:items-center gap-2 sm:gap-3 lg:gap-2.5 xl:gap-3">
              <Input
                type="search"
                name="logsFilter"
                autoComplete="off"
                spellCheck={false}
                aria-label="Filter log messages"
                placeholder="Filter…"
                value={(table.getColumn("message")?.getFilterValue() as string) ?? ""}
                onChange={(event) =>
                  table.getColumn("message")?.setFilterValue(event.target.value)
                }
                className="w-full sm:max-w-sm h-9 sm:h-8 lg:h-7 xl:h-8 border border-fill-2 bg-transparent text-xs placeholder:text-muted-foreground/60 rounded-lg px-3 py-2"
              />
              <DropdownMenu>
                <DropdownMenuTrigger asChild>
                  <Button variant="outline" className="h-9 sm:h-8 lg:h-7 xl:h-8 text-xs sm:ml-auto">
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

            <div className="rounded-lg border border-fill-2 bg-card overflow-hidden">
              <div className="overflow-x-auto">
                <div className="inline-block min-w-full align-middle">
                  <table className="w-full min-w-[320px] sm:min-w-[640px] caption-bottom text-xs">
                    <TableHeader>
                      {table.getHeaderGroups().map((headerGroup) => (
                        <TableRow key={headerGroup.id} className="hover:bg-transparent">
                          {headerGroup.headers.map((header) => {
                            return (
                              <TableHead key={header.id} className="px-1.5 py-1.5 sm:px-3 sm:py-2.5 lg:px-2.5 lg:py-2 xl:px-3 xl:py-2.5">
                                {header.isPlaceholder
                                  ? null
                                  : flexRender(
                                      header.column.columnDef.header,
                                      header.getContext()
                                    )}
                              </TableHead>
                            )
                          })}
                        </TableRow>
                      ))}
                    </TableHeader>
                  </table>
                  <div className="max-h-[calc(100vh-16rem)] sm:max-h-[calc(100vh-30rem)] md:max-h-[calc(100vh-28rem)] lg:max-h-[calc(100vh-26rem)] xl:max-h-[calc(100vh-28rem)] overflow-y-auto scrollbar-thin">
                    <table className="w-full min-w-[320px] sm:min-w-[640px] caption-bottom text-xs">
                      <TableBody>
                        {table.getRowModel().rows?.length ? (
                          table.getRowModel().rows.map((row) => (
                            <TableRow
                              key={row.id}
                              data-state={row.getIsSelected() && "selected"}
                            >
                              {row.getVisibleCells().map((cell) => (
                                <TableCell key={cell.id} className="px-1.5 py-1.5 sm:px-3 sm:py-2.5 lg:px-2.5 lg:py-2 xl:px-3 xl:py-2.5">
                                  {flexRender(
                                    cell.column.columnDef.cell,
                                    cell.getContext()
                                  )}
                                </TableCell>
                              ))}
                            </TableRow>
                          ))
                        ) : (
                          <TableRow className="hover:bg-transparent">
                            <TableCell
                              colSpan={columns.length}
                              className="h-24 text-center"
                            >
                              No logs found for this period.
                            </TableCell>
                          </TableRow>
                        )}
                      </TableBody>
                    </table>
                  </div>
                </div>
              </div>
            </div>

            <div className="flex flex-col sm:flex-row items-stretch sm:items-center justify-between gap-2 sm:gap-3 lg:gap-2.5 xl:gap-3 pt-0.5 sm:pt-1">
              <div className="text-muted-foreground text-xs text-center sm:text-left">
                {table.getFilteredSelectedRowModel().rows.length} of{" "}
                {table.getFilteredRowModel().rows.length} row(s) selected.
              </div>
              <div className="flex items-center gap-2">
                <Button
                  variant="outline"
                  size="sm"
                  onClick={() => table.previousPage()}
                  disabled={!table.getCanPreviousPage()}
                  className="flex-1 sm:flex-none h-9 sm:h-8 lg:h-7 xl:h-8 border border-fill-2 hover:bg-fill-2 text-xs transition-colors duration-300"
                >
                  Previous
                </Button>
                <Button
                  variant="outline"
                  size="sm"
                  onClick={() => table.nextPage()}
                  disabled={!table.getCanNextPage()}
                  className="flex-1 sm:flex-none h-9 sm:h-8 lg:h-7 xl:h-8 border border-fill-2 hover:bg-fill-2 text-xs transition-colors duration-300"
                >
                  Next
                </Button>
              </div>
            </div>
          </motion.div>
        </div>
      )}
    </div>
      </div>
    </>
  )
}
