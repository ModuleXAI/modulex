// Modified for the self-hosted version of ModuleX.
"use client"

import {
    AlertDialog,
    AlertDialogAction,
    AlertDialogCancel,
    AlertDialogContent,
    AlertDialogDescription,
    AlertDialogFooter,
    AlertDialogHeader,
    AlertDialogTitle,
} from '@/components/ui/alert-dialog'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { HeadBar } from '@/components/shell/head-bar'
import { Checkbox } from '@/components/ui/checkbox'
import {
    Dialog,
    DialogContent,
    DialogDescription,
    DialogFooter,
    DialogHeader,
    DialogTitle,
} from '@/components/ui/dialog'
import {
    DropdownMenu,
    DropdownMenuCheckboxItem,
    DropdownMenuContent,
    DropdownMenuItem,
    DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { Skeleton } from '@/components/ui/skeleton'
import { SkeletonTable } from '@/components/animated/animated-skeleton'
import { InlineSettingsSurface } from '@/components/settings/inline-settings-surface'
import { getTeamColumnVisibility } from '@/components/settings/settings-config'
import {
    Table,
    TableBody,
    TableCell,
    TableHead,
    TableHeader,
    TableRow,
} from '@/components/ui/table'
import { Textarea } from '@/components/ui/textarea'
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
import { useUser } from '@/lib/auth/local-user'
import { cn } from '@/lib/utils'
import { statusBadgeClass, statusBorderClass, statusTextClass, type StatusKind } from '@/lib/status-styles'
import { ArrowLeft, ArrowUpDown, ChevronDown, Loader2, MoreHorizontal, Plus } from 'lucide-react'
import { motion } from 'motion/react'
import * as React from 'react'
import { toast } from 'sonner'
import { useUsers, useInvalidateDashboard, UserType } from '@/hooks/use-dashboard-query'
import { useOrganizationRole } from '@/hooks/use-organization-role'
import { track } from '@/lib/analytics'

import { getSelectedOrganizationId } from '@/lib/utils/organization'

function invitationLink(data: { invitation: { token: string; id: string; existing_user?: boolean } }) {
  const { invitation } = data
  if (invitation.existing_user) return `${location.origin}/accept-invitation?invitation_id=${encodeURIComponent(invitation.id)}`
  return `${location.origin}/auth/sign-up#invite=${encodeURIComponent(invitation.token)}`
}

async function readErrorDetail(res: Response): Promise<string> {
  try {
    const data: unknown = await res.json()
    if (data && typeof data === 'object') {
      for (const key of ['detail', 'error', 'message'] as const) {
        const value = (data as Record<string, unknown>)[key]
        if (typeof value === 'string' && value) return value
      }
    }
  } catch {}
  return `Request failed (${res.status})`
}

function TeamInviteSurface({
  embedded,
  open,
  onOpenChange,
  children,
}: {
  embedded: boolean
  open: boolean
  onOpenChange: (open: boolean) => void
  children: React.ReactNode
}) {
  if (embedded) {
    if (!open) return null
    return (
      <Dialog open={open} onOpenChange={onOpenChange} modal={false}>
        <InlineSettingsSurface
          onDismiss={() => onOpenChange(false)}
          role="dialog"
          aria-modal="true"
          aria-label="Invite user"
          className="absolute inset-0 z-20 flex flex-col overflow-y-auto overscroll-contain bg-(--dialog-surface) p-4"
        >
          <Button
            type="button"
            variant="ghost"
            size="sm"
            onClick={() => onOpenChange(false)}
            className="mb-3 size-7 shrink-0 p-0 [&_svg]:size-4"
            aria-label="Back to team"
          >
            <ArrowLeft size={16} strokeWidth={1.5} aria-hidden />
          </Button>
          <div className="mx-auto w-full max-w-lg">{children}</div>
        </InlineSettingsSurface>
      </Dialog>
    )
  }

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-h-[calc(100vh-4rem)] w-[calc(100vw-2rem)] overflow-y-auto p-4 sm:max-w-[425px] sm:p-6 md:max-w-[500px]">
        {children}
      </DialogContent>
    </Dialog>
  )
}

function InlineTeamConfirmation({
  title,
  description,
  cancelLabel,
  confirmLabel,
  onCancel,
  onConfirm,
}: {
  title: string
  description: React.ReactNode
  cancelLabel: string
  confirmLabel: string
  onCancel: () => void
  onConfirm: () => void
}) {
  const titleId = React.useId()

  return (
    <InlineSettingsSurface
      onDismiss={onCancel}
      role="alertdialog"
      aria-modal="true"
      aria-labelledby={titleId}
      className="absolute inset-x-4 top-4 z-20 flex flex-col gap-3 rounded-lg border border-(--status-danger-br) bg-(--status-danger-0) p-4 shadow-lg"
    >
      <div className="flex flex-col gap-1">
        <h3 id={titleId} className="text-sm font-medium">{title}</h3>
        <p className="text-xs text-(--text-secondary)">{description}</p>
      </div>
      <div className="flex justify-end gap-2">
        <Button
          variant="outline"
          size="sm"
          onClick={onCancel}
          data-inline-settings-focus
          className="h-8 text-xs"
        >
          {cancelLabel}
        </Button>
        <Button variant="destructive" size="sm" onClick={onConfirm} className="h-8 text-xs">
          {confirmLabel}
        </Button>
      </div>
    </InlineSettingsSurface>
  )
}

interface TeamSettingsContentProps {
  embedded?: boolean
}

export function TeamSettingsContent({ embedded = false }: TeamSettingsContentProps) {
  const isMobile = useIsMobile()
  const [page, setPage] = React.useState(1)
  const [limit] = React.useState(10)
  const [inviteOpen, setInviteOpen] = React.useState(false)
  const [inviteEmail, setInviteEmail] = React.useState('')
  // Invites are always admin — the member role was retired (orgs are admin/owner only),
  // so there is no role picker.
  const [inviteRole, setInviteRole] = React.useState<'admin'>('admin')
  const [inviteMessage, setInviteMessage] = React.useState('')
  const [inviting, setInviting] = React.useState(false)
  const [inviteEmailError, setInviteEmailError] = React.useState<string | null>(null)
  const [inviteLink, setInviteLink] = React.useState('')

  const validateInviteEmail = (value: string): string | null => {
    const trimmed = value.trim()
    if (!trimmed) return 'Email is required. Enter the address of the person to invite.'
    if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(trimmed)) return 'Enter a valid email address, e.g. user@example.com.'
    return null
  }

  // React Query for users data
  const { data: resp, isLoading: loading, isError, error, refetch } = useUsers({ page, limit })
  const { invalidateUsers } = useInvalidateDashboard()

  // Table state
  const [sorting, setSorting] = React.useState<SortingState>([])
  const [columnFilters, setColumnFilters] = React.useState<ColumnFiltersState>([])
  const [columnVisibility, setColumnVisibility] = React.useState<VisibilityState>({})
  const [rowSelection, setRowSelection] = React.useState({})

  // Dialog and mobile widths use a reduced default column set. The Columns
  // menu still exposes every hideable column without duplicating table logic.
  React.useEffect(() => {
    setColumnVisibility(getTeamColumnVisibility({ embedded, isMobile }))
  }, [embedded, isMobile])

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

  const { user } = useUser()
  // Member management (invite / remove / cancel / re-invite) is owner-only. This
  // is the UX layer; the backend enforces the same rule (see the BE change).
  const { isOwner: canManageMembers } = useOrganizationRole()
  const [currentUserEmail, setCurrentUserEmail] = React.useState<string | null>(null)

  React.useEffect(() => {
    if (user?.primaryEmailAddress?.emailAddress) {
      setCurrentUserEmail(user.primaryEmailAddress.emailAddress.toLowerCase())
    }
  }, [user])

  const [removeTarget, setRemoveTarget] = React.useState<{ id: string; email: string } | null>(null)
  const [cancelInviteTarget, setCancelInviteTarget] = React.useState<{ id: string; email: string } | null>(null)

  const handleInvitationAction = React.useCallback(async (invitationId: string, action: 'cancel' | 'reinvite') => {
    const failTitle = action === 'cancel' ? 'Failed to cancel invitation' : 'Failed to send invitation'
    try {
      const orgId = getSelectedOrganizationId()
      const qs = orgId ? `?organization_id=${encodeURIComponent(orgId)}` : ''
      const res = await fetch(`/api/invitations/${encodeURIComponent(invitationId)}/${action}${qs}`, { method: 'POST' })
      if (!res.ok) {
        toast.error(failTitle, { description: await readErrorDetail(res) })
        return
      }
      if (action === 'reinvite') setInviteLink(invitationLink(await res.json()))
      else toast.success('Invitation cancelled')
      invalidateUsers()
    } catch (error) {
      toast.error(failTitle, { description: (error as Error).message })
    }
  }, [invalidateUsers])

  const handleUserRemove = React.useCallback(async (userId: string) => {
    try {
      const orgId = getSelectedOrganizationId()
      if (!orgId) {
        toast.error('Failed to remove member', { description: 'No organization selected. Select an organization and try again.' })
        return
      }
      const res = await fetch(`/api/users/${encodeURIComponent(userId)}?organization_id=${encodeURIComponent(orgId)}`, { method: 'DELETE' })
      if (res.ok) {
        track('organization_member_removed', { member_user_id: userId })
        toast.success('Member removed')
        invalidateUsers()
      } else {
        toast.error('Failed to remove member', { description: await readErrorDetail(res) })
      }
    } catch (error) {
      toast.error('Failed to remove member', { description: (error as Error).message })
    }
  }, [invalidateUsers])

  // Listen for organization changes
  React.useEffect(() => {
    const onOrgChanged = () => {
      setPage(1)
      invalidateUsers()
    }
    const onOrgCleared = () => {
      setPage(1)
    }

    window.addEventListener('organization-changed', onOrgChanged)
    window.addEventListener('organization-cleared', onOrgCleared)

    return () => {
      window.removeEventListener('organization-changed', onOrgChanged)
      window.removeEventListener('organization-cleared', onOrgCleared)
    }
  }, [invalidateUsers])

  const total = resp?.total ?? 0
  const totalPages = resp?.total_pages ?? 1

  // Define columns
  const columns: ColumnDef<UserType>[] = React.useMemo(() => [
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
      size: 35,
    },
    {
      accessorKey: "email",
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
      cell: ({ row }) => {
        const user = row.original
        return <div className="truncate lowercase" title={user.email || user.username || '-'}>{user.email || user.username || '-'}</div>
      },
      size: 180,
    },
    {
      accessorKey: "role",
      header: "Role",
      cell: ({ row }) => {
        const role = (row.getValue("role") as string || '').toLowerCase()
        return (
          <div className="flex justify-start">
            <Badge
              variant={role === 'owner' ? 'default' : role === 'admin' ? 'secondary' : 'outline'}
              className={cn(
                'text-xs px-1.5 py-0.5',
                'bg-muted text-muted-foreground border-fill-2'
              )}
            >
              {row.getValue("role") || 'admin'}
            </Badge>
          </div>
        )
      },
      size: 85,
    },
    {
      accessorKey: "is_active",
      header: "Status",
      cell: ({ row }) => {
        const user = row.original
        const statusText = user.is_invitation
          ? (user.invitation_status || 'pending')
          : (user.is_active ? 'active' : 'inactive')

        const statusLower = statusText.toLowerCase()
        const statusKind: StatusKind =
          statusLower === 'active'
            ? 'success'
            : statusLower === 'inactive'
            ? 'warning'
            : statusLower === 'pending'
            ? 'pending'
            : 'error'
        return (
          <div className="flex justify-start">
            <Badge
              variant={
                statusLower === 'active'
                  ? 'outline'
                  : statusLower === 'cancelled'
                  ? 'destructive'
                  : 'secondary'
              }
              className={cn(
                'text-xs px-1.5 py-0.5',
                statusBadgeClass[statusKind],
                statusBorderClass[statusKind]
              )}
            >
              {statusText}
            </Badge>
          </div>
        )
      },
      size: 85,
    },
    {
      accessorKey: "last_active_at",
      header: "Last active",
      cell: ({ row }) => {
        const date = row.getValue("last_active_at") as string | null
        return (
          <div className="truncate tabular-nums">{date ? new Intl.DateTimeFormat(undefined, { dateStyle: 'medium', timeStyle: 'short' }).format(new Date(date)) : '-'}</div>
        )
      },
      size: 155,
    },
    {
      id: "actions",
      header: "",
      enableHiding: false,
      cell: ({ row }) => {
        const user = row.original
        const isOwner = (user.role || '').toLowerCase() === 'owner'
        const isCurrentUser = currentUserEmail && user.email &&
          user.email.toLowerCase() === currentUserEmail

        // Owner-only: non-owners get no row actions (remove / cancel / re-invite).
        if (!canManageMembers) return null
        if (isOwner || isCurrentUser) return null

        const isInvitation = !!user.is_invitation
        const isPending = isInvitation && (user.invitation_status || '').toLowerCase() === 'pending'

        return (
          <div className="flex justify-end">
            <DropdownMenu>
              <DropdownMenuTrigger asChild>
                <Button
                  type="button"
                  variant="ghost"
                  className="h-6 w-6 p-0"
                  aria-label="User actions"
                >
                  <MoreHorizontal size={14} strokeWidth={1.5} aria-hidden="true" />
                </Button>
              </DropdownMenuTrigger>
              <DropdownMenuContent align="end">
                {isInvitation ? (
                  <>
                    {isPending && (
                      <DropdownMenuItem
                        className="text-xs text-destructive focus:text-destructive"
                        onClick={() => setCancelInviteTarget({ id: user.invitation_id || user.id, email: user.email || user.username || 'this user' })}
                      >
                        Cancel invitation
                      </DropdownMenuItem>
                    )}
                    <DropdownMenuItem
                      className="text-xs"
                      onClick={() => handleInvitationAction(user.invitation_id || user.id, 'reinvite')}
                    >
                      Re-invite
                    </DropdownMenuItem>
                  </>
                ) : (
                  <DropdownMenuItem
                    className="text-xs text-destructive focus:text-destructive"
                    onClick={() => setRemoveTarget({ id: user.id, email: user.email || user.username || 'this user' })}
                  >
                    Remove from organization
                  </DropdownMenuItem>
                )}
              </DropdownMenuContent>
            </DropdownMenu>
          </div>
        )
      },
      size: 50,
    },
  ], [currentUserEmail, handleInvitationAction, canManageMembers])

  // Memoize table data
  const tableData = React.useMemo(() => {
    const users = resp?.users ?? []
    if (!currentUserEmail) return users

    const currentUser = users.find(u => u.email && u.email.toLowerCase() === currentUserEmail)
    const otherUsers = users.filter(u => !u.email || u.email.toLowerCase() !== currentUserEmail)

    return currentUser ? [currentUser, ...otherUsers] : users
  }, [resp?.users, currentUserEmail])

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
    onPaginationChange: setPagination,
    state: {
      sorting,
      columnFilters,
      columnVisibility,
      rowSelection,
      pagination,
    },
  })

  const teamActions = (
    <div className="flex flex-wrap items-center justify-end gap-2">
      <Button variant="outline" size="sm" className="h-8 px-3 text-xs" onClick={() => refetch()}>
        Refresh
      </Button>
      {canManageMembers ? (
        // A full seat quota surfaces INSIDE the flow (the proration preview's
        // 403 routes to the upgrade CTA) — the entry button stays a plain verb.
        <Button
          variant="outline"
          size="sm"
          className="h-8 px-3 text-xs"
          onClick={() => setInviteOpen(true)}
        >
          <Plus size={14} strokeWidth={2} aria-hidden="true" />
          Invite user
        </Button>
      ) : null}
    </div>
  )
  const teamFilter = (
    <Input
      type="search"
      name="userFilter"
      autoComplete="off"
      spellCheck={false}
      aria-label="Filter users by email"
      placeholder="Filter members…"
      value={(table.getColumn('email')?.getFilterValue() as string) ?? ''}
      onChange={event =>
        table.getColumn('email')?.setFilterValue(event.target.value)
      }
      className={cn(
        'w-full border border-(--field-border) bg-(--field-bg) px-3 py-2 text-xs placeholder:text-(--field-placeholder) hover:border-(--field-border) focus-visible:border-(--border-strong)',
        embedded
          ? 'h-8 min-w-0 flex-1 rounded-md'
          : 'h-9 rounded-lg sm:h-8 sm:max-w-sm lg:h-7 xl:h-8'
      )}
    />
  )
  const columnPicker = (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <Button
          variant="outline"
          className={cn(
            'shrink-0 text-xs',
            embedded ? 'h-8' : 'h-9 sm:ml-auto sm:h-8 lg:h-7 xl:h-8'
          )}
        >
          Columns <ChevronDown className="ml-2" size={12} strokeWidth={1.5} />
        </Button>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="end">
        {table
          .getAllColumns()
          .filter(column => column.getCanHide())
          .map(column => (
            <DropdownMenuCheckboxItem
              key={column.id}
              className="capitalize"
              checked={column.getIsVisible()}
              onCheckedChange={value => column.toggleVisibility(!!value)}
            >
              {column.id}
            </DropdownMenuCheckboxItem>
          ))}
      </DropdownMenuContent>
    </DropdownMenu>
  )
  const embeddedInteractionOpen =
    embedded && Boolean(inviteOpen || removeTarget || cancelInviteTarget)

  return (
    <div className="relative flex min-h-0 flex-1 flex-col">
      {embedded ? (
        <div
          inert={embeddedInteractionOpen ? true : undefined}
          aria-hidden={embeddedInteractionOpen || undefined}
          className="flex shrink-0 flex-col items-stretch gap-2 border-b border-fill-2 pb-3 sm:flex-row sm:items-center"
        >
          {teamFilter}
          <div className="flex shrink-0 items-center justify-end gap-2">
            {columnPicker}
            {teamActions}
          </div>
        </div>
      ) : (
        <HeadBar label="Users" showPanelButton={false} right={teamActions} />
      )}
      <div
        className={cn(
          'min-h-0 flex-1 overscroll-contain',
          embedded ? 'flex flex-col pt-3' : 'overflow-y-auto'
        )}
      >
        <div
          className={cn(
            'relative mx-auto flex w-full max-w-[1920px] flex-col',
            embedded ? 'min-h-0 flex-1' : 'gap-4 px-3 py-2 sm:px-4 lg:px-5 xl:px-6'
          )}
        >
          <div
            inert={embeddedInteractionOpen ? true : undefined}
            aria-hidden={embeddedInteractionOpen || undefined}
            className={cn('flex flex-col', embedded ? 'min-h-0 flex-1' : 'gap-4')}
          >
            {embedded ? null : (
              <p className="text-xs text-muted-foreground">Manage members and invitations.</p>
            )}
            {loading ? (
              <div className="flex min-h-0 w-full flex-1 flex-col gap-3">
                {embedded ? null : (
                  <div className="flex flex-col items-stretch gap-2 sm:flex-row sm:items-center sm:gap-3 lg:gap-2.5 xl:gap-3">
                    <Skeleton className="h-9 w-full max-w-sm sm:h-8 lg:h-7 xl:h-8" />
                    <Skeleton className="h-9 w-32 sm:ml-auto sm:h-8 lg:h-7 xl:h-8" />
                  </div>
                )}
                <div className="min-h-0 flex-1 overflow-hidden rounded-lg border border-fill-2 bg-card p-3">
                  <SkeletonTable rows={embedded ? 6 : 8} columns={embedded ? 5 : 8} />
                </div>
                <div className="flex shrink-0 flex-col items-stretch justify-between gap-2 pt-1 sm:flex-row sm:items-center sm:gap-3 sm:pt-2 lg:gap-2.5 xl:gap-3">
                  <Skeleton className="h-4 w-36" />
                  <div className="flex gap-2 sm:gap-3">
                    <Skeleton className="h-8 w-20 flex-1 sm:flex-none" />
                    <Skeleton className="h-8 w-16 flex-1 sm:flex-none" />
                  </div>
                </div>
              </div>
            ) : isError ? (
              <div className={cn('text-xs', statusTextClass.error)}>
                {(error as Error)?.message || 'Failed to load'}
              </div>
            ) : (
              <motion.div
                className={cn('flex w-full flex-col', embedded && 'min-h-0 flex-1')}
                initial={{ opacity: 0 }}
                animate={{ opacity: 1 }}
                transition={{ duration: 0.2 }}
              >
                {embedded ? null : (
                  <div className="mb-3 flex flex-col items-stretch gap-2 sm:mb-4 sm:flex-row sm:items-center lg:mb-3 xl:mb-4">
                    {teamFilter}
                    {columnPicker}
                  </div>
                )}

                <div
                  className={cn(
                    'overflow-hidden rounded-lg border border-fill-2 bg-card',
                    embedded && 'min-h-0 flex-1 [&>div]:h-full'
                  )}
                >
                  {/* User-approved Team exception: identifiers and timestamps use Inter on this table. */}
                  <Table
                    className={cn(
                      'min-w-[320px] font-sans text-sm',
                      embedded ? 'sm:min-w-[540px]' : 'sm:min-w-[640px]'
                    )}
                  >
                    {/* Sticky needs an OPAQUE backing: bg-card is a translucent
                        veil in dark, so scrolling rows showed through the header. */}
                    <TableHeader
                      className={cn(embedded && 'sticky top-0 z-10 bg-(--dialog-surface)')}
                    >
                      {table.getHeaderGroups().map(headerGroup => (
                        <TableRow
                          key={headerGroup.id}
                          className="border-fill-2 hover:bg-transparent"
                        >
                          {headerGroup.headers.map(header => (
                            <TableHead
                              key={header.id}
                              className={cn('px-3', embedded ? 'h-8' : 'h-9')}
                            >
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
                        table.getRowModel().rows.map(row => (
                          <TableRow
                            key={row.id}
                            data-state={row.getIsSelected() && 'selected'}
                            className={cn(
                              'border-fill-2 hover:bg-fill-2',
                              embedded ? 'h-9' : 'h-10'
                            )}
                          >
                            {row.getVisibleCells().map(cell => (
                              <TableCell
                                key={cell.id}
                                className={cn('px-3', embedded ? 'py-1.5' : 'py-2')}
                              >
                                {flexRender(
                                  cell.column.columnDef.cell,
                                  cell.getContext()
                                )}
                              </TableCell>
                            ))}
                          </TableRow>
                        ))
                      ) : (
                        <TableRow className="border-fill-2 hover:bg-transparent">
                          <TableCell
                            colSpan={columns.length}
                            className="h-24 px-3 text-center text-muted-foreground"
                          >
                            No users found.
                          </TableCell>
                        </TableRow>
                      )}
                    </TableBody>
                  </Table>
                </div>

                <div
                  className={cn(
                    'flex shrink-0 flex-col items-stretch justify-between gap-2 sm:flex-row sm:items-center',
                    embedded
                      ? 'pt-3'
                      : 'pt-3 sm:gap-3 sm:pt-4 lg:gap-2.5 lg:pt-3 xl:gap-3 xl:pt-4'
                  )}
                >
                  <div className="text-center text-xs text-muted-foreground sm:text-left">
                    {embedded
                      ? `${table.getFilteredRowModel().rows.length} members`
                      : `${table.getFilteredSelectedRowModel().rows.length} of ${table.getFilteredRowModel().rows.length} row(s) selected.`}
                  </div>
                  <div className="flex items-center gap-2 sm:gap-3">
                    <Button
                      variant="outline"
                      size="sm"
                      onClick={() => setPage(p => Math.max(1, p - 1))}
                      disabled={page <= 1}
                      className={cn(
                        'flex-1 text-xs sm:flex-none',
                        embedded ? 'h-8' : 'h-9 sm:h-8 lg:h-7 xl:h-8'
                      )}
                    >
                      Previous
                    </Button>
                    <Button
                      variant="outline"
                      size="sm"
                      onClick={() => setPage(p => p + 1)}
                      disabled={page >= totalPages}
                      className={cn(
                        'flex-1 text-xs sm:flex-none',
                        embedded ? 'h-8' : 'h-9 sm:h-8 lg:h-7 xl:h-8'
                      )}
                    >
                      Next
                    </Button>
                  </div>
                </div>
              </motion.div>
            )}
          </div>
        </div>
      </div>
      <TeamInviteSurface embedded={embedded} open={Boolean(inviteLink)} onOpenChange={open => { if (!open) setInviteLink('') }}>
        <DialogHeader>
          <DialogTitle>Share the invitation</DialogTitle>
          <DialogDescription>
            Send this private link to the invited person. It expires in seven days.
            You can create a new link using Re-invite.
          </DialogDescription>
        </DialogHeader>
        <Input aria-label="Invitation link" value={inviteLink} readOnly onFocus={e => e.currentTarget.select()} />
        <DialogFooter>
          <Button variant="outline" onClick={() => setInviteLink('')}>Done</Button>
          <Button onClick={async () => {
            try { await navigator.clipboard.writeText(inviteLink); toast.success('Invitation link copied') }
            catch { toast.error('Select and copy the link above.') }
          }}>Copy link</Button>
        </DialogFooter>
      </TeamInviteSurface>
      <TeamInviteSurface
        embedded={embedded}
        open={inviteOpen}
        onOpenChange={open => {
          setInviteOpen(open)
          if (!open) setInviteEmailError(null)
        }}
      >
          <DialogHeader>
            <DialogTitle className="text-sm font-medium">Invite user</DialogTitle>
            <DialogDescription className="text-xs">
              Invite a trusted person as a workspace admin. Only the owner can manage members.
            </DialogDescription>
          </DialogHeader>
          <form
            noValidate
            onSubmit={async (e) => {
              e.preventDefault()
              const emailError = validateInviteEmail(inviteEmail)
              if (emailError) {
                setInviteEmailError(emailError)
                return
              }
              setInviteEmailError(null)
              try {
                setInviting(true)
                const orgId = getSelectedOrganizationId()
                const qs = orgId ? `?organization_id=${encodeURIComponent(orgId)}` : ''
                const res = await fetch(`/api/invitations/invite${qs}`, {
                  method: 'POST',
                  headers: { 'Content-Type': 'application/json' },
                  body: JSON.stringify({
                    invited_email: inviteEmail.trim(),
                    role: inviteRole,
                    invitation_message: inviteMessage || undefined,
                  }),
                })
                if (res.ok) {
                  setInviteLink(invitationLink(await res.json()))
                  setInviteOpen(false)
                  setInviteEmail('')
                  setInviteMessage('')
                  setInviteRole('admin')
                  invalidateUsers()
                } else {
                  toast.error('Could not create invitation', { description: await readErrorDetail(res) })
                }
              } catch (error) {
                toast.error('Failed to send invitation', { description: (error as Error).message })
              } finally {
                setInviting(false)
              }
            }}
          >
            <div className="space-y-3 py-3 sm:py-4">
              <div className="space-y-1.5">
                <Label htmlFor="invite-email" className="text-sm">Email <span className="text-destructive" aria-hidden="true">*</span></Label>
                <Input
                  id="invite-email"
                  type="email"
                  name="inviteEmail"
                  autoComplete="off"
                  spellCheck={false}
                  data-inline-settings-focus={embedded ? true : undefined}
                  required
                  placeholder="user@example.com"
                  value={inviteEmail}
                  onChange={(e) => {
                    setInviteEmail(e.target.value)
                    if (inviteEmailError && !validateInviteEmail(e.target.value)) setInviteEmailError(null)
                  }}
                  onBlur={() => {
                    if (inviteEmail.trim()) setInviteEmailError(validateInviteEmail(inviteEmail))
                  }}
                  aria-invalid={inviteEmailError ? true : undefined}
                  aria-describedby={inviteEmailError ? 'invite-email-error' : undefined}
                  className="h-8 text-xs border-(--field-border) hover:border-(--field-border) focus-visible:border-(--border-strong) bg-(--field-bg)"
                />
                {inviteEmailError && (
                  <p id="invite-email-error" className="text-xs text-destructive">{inviteEmailError}</p>
                )}
              </div>
              {/* Role is fixed (orgs are admin/owner only) — a read-only row,
                  not a pseudo form field. */}
              <div className="flex h-8 items-center justify-between rounded-md bg-fill-3 px-3 before:inside-border before:border-fill-3 relative">
                <span className="text-xs text-(--text-secondary)">Role</span>
                <span className="text-xs font-medium text-(--text-primary)">Admin</span>
              </div>
              <div className="space-y-1.5">
                <Label htmlFor="invite-message" className="text-sm">Message <span className="text-muted-foreground">(optional)</span></Label>
                <Textarea
                  id="invite-message"
                  name="inviteMessage"
                  autoComplete="off"
                  placeholder="Would you like to join our organization?"
                  value={inviteMessage}
                  onChange={(e) => setInviteMessage(e.target.value)}
                  rows={3}
                  className="text-xs border-(--field-border) hover:border-(--field-border) focus-visible:border-(--border-strong) bg-(--field-bg)"
                />
              </div>

            </div>
            <DialogFooter>
              <Button
                type="button"
                variant="outline"
                size="sm"
                onClick={() => setInviteOpen(false)}
                className="h-8 px-3 text-xs"
              >
                Cancel
              </Button>
              <Button
                type="submit"
                size="sm"
                disabled={inviting}
                className="h-8 px-3 text-xs"
              >
                {inviting ? 'Inviting…' : 'Create link'}
              </Button>
            </DialogFooter>
          </form>
      </TeamInviteSurface>
      {embedded && removeTarget ? (
        <InlineTeamConfirmation
          title="Remove member?"
          description={
            <><span className="font-mono">{removeTarget.email}</span> will lose access to this organization.</>
          }
          cancelLabel="Cancel"
          confirmLabel="Remove"
          onCancel={() => setRemoveTarget(null)}
          onConfirm={() => {
            handleUserRemove(removeTarget.id)
            setRemoveTarget(null)
          }}
        />
      ) : null}
      {embedded ? null : <AlertDialog open={!!removeTarget} onOpenChange={(open) => { if (!open) setRemoveTarget(null) }}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>Remove member?</AlertDialogTitle>
            <AlertDialogDescription>
              <span className="font-mono">{removeTarget?.email}</span> will lose access to this organization.
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>Cancel</AlertDialogCancel>
            <AlertDialogAction
              className="bg-destructive text-destructive-foreground hover:bg-destructive/90"
              onClick={() => {
                if (removeTarget) handleUserRemove(removeTarget.id)
                setRemoveTarget(null)
              }}
            >
              Remove
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>}
      {embedded && cancelInviteTarget ? (
        <InlineTeamConfirmation
          title="Cancel invitation?"
          description={
            <>The pending invitation for <span className="font-mono">{cancelInviteTarget.email}</span> will no longer be valid.</>
          }
          cancelLabel="Keep"
          confirmLabel="Cancel invitation"
          onCancel={() => setCancelInviteTarget(null)}
          onConfirm={() => {
            handleInvitationAction(cancelInviteTarget.id, 'cancel')
            setCancelInviteTarget(null)
          }}
        />
      ) : null}
      {embedded ? null : <AlertDialog open={!!cancelInviteTarget} onOpenChange={(open) => { if (!open) setCancelInviteTarget(null) }}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>Cancel invitation?</AlertDialogTitle>
            <AlertDialogDescription>
              The pending invitation for <span className="font-mono">{cancelInviteTarget?.email}</span> will no longer be valid.
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>Keep</AlertDialogCancel>
            <AlertDialogAction
              className="bg-destructive text-destructive-foreground hover:bg-destructive/90"
              onClick={() => {
                if (cancelInviteTarget) handleInvitationAction(cancelInviteTarget.id, 'cancel')
                setCancelInviteTarget(null)
              }}
            >
              Cancel invitation
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>}
    </div>
  );
}
