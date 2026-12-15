import { useQuery, useQueryClient } from '@tanstack/react-query'
import { organizationsAPI, Organization } from '@/lib/api/organizations'

export const ORGANIZATIONS_QUERY_KEY = ['my-organizations'] as const

export interface OrganizationsData {
  organizations: Organization[]
  total: number
}

export function useMyOrganizations(options?: { enabled?: boolean }) {
  return useQuery<OrganizationsData>({
    queryKey: ORGANIZATIONS_QUERY_KEY,
    queryFn: () => organizationsAPI.fetchMyOrganizations(),
    enabled: options?.enabled ?? true,
    staleTime: 5 * 60 * 1000, // 5 minutes - organizations rarely change
    gcTime: 30 * 60 * 1000, // 30 minutes cache
    refetchOnWindowFocus: 'always',
    refetchOnMount: 'always',
  })
}

export function useInvalidateOrganizations() {
  const queryClient = useQueryClient()

  return () => {
    queryClient.invalidateQueries({ queryKey: ORGANIZATIONS_QUERY_KEY })
  }
}

export function usePrefetchOrganizations() {
  const queryClient = useQueryClient()

  return () => {
    queryClient.prefetchQuery({
      queryKey: ORGANIZATIONS_QUERY_KEY,
      queryFn: () => organizationsAPI.fetchMyOrganizations(),
    })
  }
}
