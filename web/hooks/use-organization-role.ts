'use client'

import { useState, useEffect } from 'react'

type OrganizationRole = 'owner' | 'admin'

interface OrganizationRoleResult {
  role: OrganizationRole | null
  isOwner: boolean
  isAdmin: boolean
  isViewOnly: boolean
  canEdit: boolean
  isLoading: boolean
}

/**
 * Hook to get the current organization's role for the user.
 *
 * Orgs have only owner/admin — both have full edit access. The view-only
 * `member` role was retired, so `isViewOnly` is always false; it is kept on the
 * result so the workflow edit-gating consumers compile unchanged.
 */
export function useOrganizationRole(): OrganizationRoleResult {
  const [role, setRole] = useState<OrganizationRole | null>(null)
  const [isLoading, setIsLoading] = useState(true)

  useEffect(() => {
    const loadRole = () => {
      try {
        const stored = localStorage.getItem('modulex_selected_organization')
        if (stored) {
          const org = JSON.parse(stored)
          const orgRole = (org.role || 'admin').toLowerCase() as OrganizationRole
          setRole(orgRole)
        } else {
          setRole(null)
        }
      } catch {
        setRole(null)
      } finally {
        setIsLoading(false)
      }
    }

    loadRole()

    // 'storage' only fires in OTHER tabs. Same-tab org switches dispatch these
    // custom events (see organization-switcher / use-app-organization), so the
    // role must refresh on them too — otherwise edit permissions stay stale
    // until a full reload.
    const handleStorageChange = (e: StorageEvent) => {
      if (e.key === 'modulex_selected_organization') {
        loadRole()
      }
    }

    window.addEventListener('storage', handleStorageChange)
    window.addEventListener('organization-changed', loadRole)
    window.addEventListener('organization-cleared', loadRole)
    return () => {
      window.removeEventListener('storage', handleStorageChange)
      window.removeEventListener('organization-changed', loadRole)
      window.removeEventListener('organization-cleared', loadRole)
    }
  }, [])

  return {
    role,
    isOwner: role === 'owner',
    isAdmin: role === 'admin',
    isViewOnly: false,
    canEdit: role === 'owner' || role === 'admin',
    isLoading
  }
}
