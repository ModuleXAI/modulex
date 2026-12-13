'use client'

import { useState, useEffect, useCallback } from 'react'

interface AppOrganization {
  id: string
  name: string
  slug: string
  role?: string
  [key: string]: any
}

interface UseAppOrganizationResult {
  organization: AppOrganization | null
  organizationId: string | null
  isLoading: boolean
}

const STORAGE_KEY = 'modulex_selected_organization'

/**
 * Hook to get the current selected organization from localStorage.
 *
 * This uses the app's own organization management system (localStorage)
 * instead of Clerk's useOrganization hook, which may not be synchronized.
 *
 * The organization is set by OrganizationSwitcher component when user
 * selects an organization.
 */
export function useAppOrganization(): UseAppOrganizationResult {
  const [organization, setOrganization] = useState<AppOrganization | null>(null)
  const [isLoading, setIsLoading] = useState(true)

  const loadOrganization = useCallback(() => {
    try {
      const stored = localStorage.getItem(STORAGE_KEY)
      if (stored) {
        const org = JSON.parse(stored) as AppOrganization
        setOrganization(org)
      } else {
        setOrganization(null)
      }
    } catch {
      setOrganization(null)
    } finally {
      setIsLoading(false)
    }
  }, [])

  useEffect(() => {
    // Initial load
    loadOrganization()

    // Listen for localStorage changes (from other tabs/windows)
    const handleStorageChange = (e: StorageEvent) => {
      if (e.key === STORAGE_KEY) {
        loadOrganization()
      }
    }

    // Listen for custom organization events (from same window)
    const handleOrgChanged = () => {
      loadOrganization()
    }

    window.addEventListener('storage', handleStorageChange)
    window.addEventListener('organization-changed', handleOrgChanged)
    window.addEventListener('organization-cleared', handleOrgChanged)

    return () => {
      window.removeEventListener('storage', handleStorageChange)
      window.removeEventListener('organization-changed', handleOrgChanged)
      window.removeEventListener('organization-cleared', handleOrgChanged)
    }
  }, [loadOrganization])

  return {
    organization,
    organizationId: organization?.id ?? null,
    isLoading,
  }
}
