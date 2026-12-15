'use client'

import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger
} from '@/components/ui/dropdown-menu'
import { cn } from '@/lib/utils'
import { setCookie } from '@/lib/utils/cookies'
import { clearSelectedOrganization, storeSelectedOrganization } from '@/lib/utils/organization'
import { Building2, Check, ChevronDown, Plus } from 'lucide-react'
import { useRouter } from 'next/navigation'
import React from 'react'
import { useUser } from '@/lib/auth/local-user'
import { CreateOrganizationDialog } from '@/components/organizations/create-organization-dialog'
import { useMyOrganizations, useInvalidateOrganizations } from '@/hooks/use-organizations-query'
import { track, groupOrganization } from '@/lib/analytics'
import { tryGuardSettingsNavigation } from '@/stores/settings-dialog-store'

type Organization = {
  id: string
  slug: string
  name: string
  domain?: string | null
  role?: string | null
  joined_at?: string | null
  is_default?: boolean | null
}

const STORAGE_KEY = 'modulex_selected_organization'

/** Single-ellipsis truncate. Workspace labels stay readable in the
    narrow sidebar trigger and dropdown rows; full name lives in
    aria-label for screen readers and tooltips. */
function truncateName(name: string, max: number = 14): string {
  return name.length > max ? `${name.slice(0, max)}…` : name
}

function loadStoredOrganization(): Organization | null {
  if (typeof window === 'undefined') return null
  try {
    const raw = window.localStorage.getItem(STORAGE_KEY)
    if (!raw) return null
    return JSON.parse(raw) as Organization
  } catch {
    return null
  }
}

export default function OrganizationSwitcher({
  className,
  variant = 'default'
}: {
  className?: string
  /** 'rail' renders a compact 68px-rail icon chip; easily relocatable. */
  variant?: 'default' | 'rail'
}) {
  const router = useRouter()
  const { user } = useUser()
  const [selected, setSelected] = React.useState<Organization | null>(null)
  const [menuOpen, setMenuOpen] = React.useState<boolean>(false)
  const [createDialogOpen, setCreateDialogOpen] = React.useState<boolean>(false)
  const selectedRef = React.useRef<Organization | null>(null)

  const { data, isLoading } = useMyOrganizations()
  const invalidateOrganizations = useInvalidateOrganizations()

  const organizations = React.useMemo(() => {
    return (data?.organizations ?? []) as Organization[]
  }, [data?.organizations])

  const updateSelection = React.useCallback((org: Organization | null, options?: { broadcast?: boolean }) => {
    const broadcast = options?.broadcast ?? true
    const previousId = selectedRef.current?.id ?? null
    const nextId = org?.id ?? null

    selectedRef.current = org
    setSelected(org)

    if (org) {
      storeSelectedOrganization(org)
      try { setCookie('selected_organization_id', org.id) } catch {}
      if (broadcast && previousId !== nextId) {
        try { window.dispatchEvent(new CustomEvent('organization-changed', { detail: org.id })) } catch {}
      }
    } else {
      clearSelectedOrganization()
      if (broadcast && previousId) {
        try { window.dispatchEvent(new CustomEvent('organization-cleared')) } catch {}
      }
    }
  }, [])

  React.useEffect(() => {
    selectedRef.current = selected
  }, [selected])

  React.useEffect(() => {
    const stored = loadStoredOrganization()
    if (stored) {
      updateSelection(stored)
    }
  }, [updateSelection])

  React.useEffect(() => {
    if (isLoading || !data) return

    const orgs = organizations
    if (orgs.length === 0) {
      if (selectedRef.current) {
        updateSelection(null)
      }
      return
    }

    const stored = loadStoredOrganization()
    const candidateIds: string[] = []
    if (stored?.id) candidateIds.push(stored.id)
    if (selectedRef.current?.id && !candidateIds.includes(selectedRef.current.id)) {
      candidateIds.push(selectedRef.current.id)
    }

    let nextSelection: Organization | null = null
    for (const id of candidateIds) {
      const match = orgs.find(org => org.id === id)
      if (match) {
        nextSelection = match
        break
      }
    }

    if (!nextSelection) {
      const ownerOrg = orgs.find(org => org.role?.toLowerCase() === 'owner')
      nextSelection = ownerOrg || orgs[0]
    }

    if (nextSelection && (
      nextSelection.id !== selectedRef.current?.id ||
      nextSelection.role !== selectedRef.current?.role
    )) {
      updateSelection(nextSelection, { broadcast: nextSelection.id !== selectedRef.current?.id })
    }
  }, [data, isLoading, organizations, updateSelection])

  React.useEffect(() => {
    const handleOrganizationCleared = () => {
      updateSelection(null, { broadcast: false })
      invalidateOrganizations()
    }

    const handleOrganizationChanged = () => {
      invalidateOrganizations()
    }

    window.addEventListener('organization-cleared', handleOrganizationCleared)
    window.addEventListener('organization-changed', handleOrganizationChanged)
    return () => {
      window.removeEventListener('organization-cleared', handleOrganizationCleared)
      window.removeEventListener('organization-changed', handleOrganizationChanged)
    }
  }, [updateSelection, invalidateOrganizations])

  const selectOrganization = (org: Organization) => {
    const previousId = selectedRef.current?.id
    updateSelection(org)

    if (previousId !== org.id) {
      track('organization_switched', {
        org_id: org.id,
        org_name: org.name,
        org_role: org.role ?? 'admin',
      })
      groupOrganization(org.id, { name: org.name, slug: org.slug, role: org.role ?? undefined })
    }

    try {
      if (previousId !== org.id) {
        router.push('/')
        router.refresh()
      }
    } catch {}
  }

  const handleSelect = (org: Organization) => {
    if (org.id === selectedRef.current?.id) return
    const proceed = () => selectOrganization(org)
    if (tryGuardSettingsNavigation({ type: 'organization', proceed })) {
      setMenuOpen(false)
      return
    }
    proceed()
  }

  const fullTriggerLabel = selected?.name || (isLoading ? 'Loading…' : 'Select workspace')
  const triggerLabel = truncateName(fullTriggerLabel)

  const sortedOrganizations = React.useMemo(() => {
    if (!selected) return organizations
    const selectedOrg = organizations.find(org => org.id === selected.id)
    const otherOrgs = organizations.filter(org => org.id !== selected.id)
    return selectedOrg ? [selectedOrg, ...otherOrgs] : organizations
  }, [organizations, selected])

  return (
    <>
      <DropdownMenu
        open={menuOpen}
        onOpenChange={(open) => { if (open) track('organization_switch_dialog_opened'); setMenuOpen(open) }}
      >
        <DropdownMenuTrigger asChild>
          {variant === 'rail' ? (
            <button
              type="button"
              className={cn(
                'relative flex items-center justify-center rounded-xl px-2 py-1.5 text-(--text-secondary) transition-colors before:inside-border before:border-fill-3 hover:bg-fill-2 hover:text-(--text-primary) focus:outline-none focus-visible:bg-fill-2 focus-visible:shadow-focus data-[state=open]:bg-fill-1 data-[state=open]:text-(--text-primary) data-[state=open]:before:border-fill-2',
                className
              )}
              aria-label={`Workspace: ${fullTriggerLabel}`}
              title={fullTriggerLabel}
              aria-haspopup="listbox"
            >
              <Building2 size={20} strokeWidth={1.5} aria-hidden />
            </button>
          ) : (
            <button
              type="button"
              className={cn('workspace-switcher-trigger', className)}
              aria-label={`Workspace: ${fullTriggerLabel}`}
              title={fullTriggerLabel}
              aria-haspopup="listbox"
            >
              <Building2
                size={16}
                strokeWidth={1.5}
                className="workspace-switcher-icon"
                aria-hidden
              />
              <span className="workspace-switcher-label">{triggerLabel}</span>
              <ChevronDown
                size={14}
                strokeWidth={1.5}
                className="workspace-switcher-chev"
                aria-hidden
              />
            </button>
          )}
        </DropdownMenuTrigger>
        <DropdownMenuContent
          side={variant === 'rail' ? 'right' : 'bottom'}
          align="start"
          sideOffset={variant === 'rail' ? 12 : 6}
          alignOffset={0}
          className="user-footer-popover workspace-switcher-popover"
        >
          {organizations.length === 0 ? (
            <DropdownMenuItem disabled className="user-footer-menu-item">
              <Building2 size={14} strokeWidth={1.5} aria-hidden />
              <span className="user-footer-menu-label">
                {isLoading ? 'Loading…' : 'No workspaces'}
              </span>
            </DropdownMenuItem>
          ) : (
            <>
              {sortedOrganizations.map(org => {
                const isSelected = selected?.id === org.id
                return (
                  <DropdownMenuItem
                    key={org.id}
                    onSelect={() => handleSelect(org)}
                    className={cn('user-footer-menu-item', isSelected && 'is-active')}
                    title={org.name}
                    aria-label={org.name}
                  >
                    {isSelected ? (
                      <Check size={14} strokeWidth={1.5} aria-hidden />
                    ) : (
                      <Building2 size={14} strokeWidth={1.5} aria-hidden />
                    )}
                    <span className="user-footer-menu-label">{truncateName(org.name)}</span>
                  </DropdownMenuItem>
                )
              })}
            </>
          )}
          {user?.role === 'INSTANCE_ADMIN' && (
            <>
              <DropdownMenuSeparator className="user-footer-menu-divider" />
              <DropdownMenuItem
                onSelect={() => setCreateDialogOpen(true)}
                className="user-footer-menu-item"
              >
                <Plus size={14} strokeWidth={2} aria-hidden />
                <span className="user-footer-menu-label">New workspace…</span>
              </DropdownMenuItem>
            </>
          )}
        </DropdownMenuContent>
      </DropdownMenu>

      <CreateOrganizationDialog
        open={createDialogOpen}
        onOpenChange={setCreateDialogOpen}
        onSuccess={() => {
          invalidateOrganizations()
        }}
      />
    </>
  )
}
