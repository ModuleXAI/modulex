// Modified for the self-hosted version of ModuleX.
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { getQueryClient } from '@/lib/query-client'
import { getSelectedOrganizationId } from '@/lib/utils/organization'

// ============================================================================
// Query Keys
// ============================================================================

export const dashboardKeys = {
  all: ['dashboard'] as const,
  analytics: () => [...dashboardKeys.all, 'analytics'] as const,
  analyticsOverview: (orgId: string | null, params?: { limit?: number; offset?: number }) =>
    [...dashboardKeys.analytics(), 'overview', orgId, params] as const,
  analyticsLLMUsage: (
    orgId: string | null,
    params?: { limit?: number; offset?: number; period?: string }
  ) => [...dashboardKeys.analytics(), 'llm-usage', orgId, params] as const,
  analyticsTools: (
    orgId: string | null,
    params?: { limit?: number; offset?: number; period?: string }
  ) => [...dashboardKeys.analytics(), 'tools', orgId, params] as const,
  users: (orgId: string | null, params?: { page?: number; limit?: number }) =>
    [...dashboardKeys.all, 'users', orgId, params] as const,
}

// ============================================================================
// Types
// ============================================================================

export type AnalyticsOverviewResponse = {
  success: boolean
  organization_id: string
  data: {
    overview: {
      active_member_count: number
      configured_integrations_count: number
      total_credentials_count: number
      total_integrations_count?: number
      credential_usage_logs: CredentialUsageLog[]
    }
  }
  meta: {
    timestamp: string
    limit: number
    offset: number
    cached: boolean
  }
}

export type CredentialUsageLog = {
  integration_name: string
  service_name: string
  auth_type: string
  credential_display_name: string
  success: boolean
  executed_at: string | null
  user_email: string
}

export type AnalyticsLLMUsageResponse = {
  success: boolean
  organization_id: string
  data: {
    total_llm_call: number
    current_month_total_llm_call: number
    request_success_rate: number
    total_completion_tokens: number
    total_prompt_tokens: number
    llm_usages: LLMUsageLog[]
  }
  meta: {
    timestamp: string
    period: '24h' | '7d' | '30d' | '90d'
    limit: number
    offset: number
    cached: boolean
  }
}

export type LLMUsageLog = {
  user_email: string
  provider: string
  model: string
  prompt_tokens: number
  completion_tokens: number
  request_time: string | null
  request_duration: number | null
  status: string
  credential_display_name: string | null
}

export type AnalyticsToolsResponse = {
  success: boolean
  organization_id: string
  data: {
    total_integrations_count: number
    configured_integrations_count: number
    total_tool_executions: number
    current_month_total_tool_executions: number
    success_rate: number
    most_used_action: {
      action_name: string
      integration_name: string
    } | null
    tool_usages: ToolUsageLog[]
  }
  meta: {
    timestamp: string
    period: '24h' | '7d' | '30d' | '90d'
    limit: number
    offset: number
    cached: boolean
  }
}

export type ToolUsageLog = {
  user_email: string
  integration_name: string
  action_name: string
  executed_at: string | null
  execution_duration_ms: number | null
  status: string
  credential_display_name: string | null
}

export type UsersResponse = {
  success: boolean
  organization_id: string
  users: UserType[]
  invitation_count?: number
  max_seats?: number
  top_member?: any
  total: number
  total_pages: number
  current_page: number
  limit: number
  has_next: boolean
  has_previous: boolean
}

export type UserType = {
  id: string
  email: string | null
  username: string | null
  avatar: string | null
  role: 'owner' | 'admin'
  is_active: boolean
  created_at: string
  updated_at?: string | null
  last_active_at?: string | null
  is_invitation?: boolean
  invitation_id?: string | null
  invitation_status?: string | null
  invitation_expires_at?: string | null
  invited_user_id?: string | null
  invited_at?: string | null
}

// ============================================================================
// Fetch Functions
// ============================================================================

async function fetchAnalyticsOverview(params: { limit?: number; offset?: number } = {}): Promise<AnalyticsOverviewResponse> {
  const orgId = getSelectedOrganizationId()
  const qs = new URLSearchParams()
  qs.set('limit', String(params.limit ?? 20))
  qs.set('offset', String(params.offset ?? 0))
  if (orgId) qs.set('organization_id', orgId)

  const res = await fetch(`/api/analytics/overview?${qs.toString()}`)
  if (!res.ok) throw new Error(`Failed (${res.status})`)
  return res.json()
}

async function fetchAnalyticsLLMUsage(params: { limit?: number; offset?: number; period?: string } = {}): Promise<AnalyticsLLMUsageResponse> {
  const orgId = getSelectedOrganizationId()
  const qs = new URLSearchParams()
  qs.set('limit', String(params.limit ?? 20))
  qs.set('offset', String(params.offset ?? 0))
  if (params.period) qs.set('period', params.period)
  if (orgId) qs.set('organization_id', orgId)

  const res = await fetch(`/api/analytics/llm-usage?${qs.toString()}`)
  if (!res.ok) throw new Error(`Failed (${res.status})`)
  return res.json()
}

async function fetchAnalyticsTools(params: { limit?: number; offset?: number; period?: string } = {}): Promise<AnalyticsToolsResponse> {
  const orgId = getSelectedOrganizationId()
  const qs = new URLSearchParams()
  qs.set('limit', String(params.limit ?? 20))
  qs.set('offset', String(params.offset ?? 0))
  if (params.period) qs.set('period', params.period)
  if (orgId) qs.set('organization_id', orgId)

  const res = await fetch(`/api/analytics/tools?${qs.toString()}`)
  if (!res.ok) throw new Error(`Failed (${res.status})`)
  return res.json()
}

async function fetchUsers(params: { page?: number; limit?: number } = {}): Promise<UsersResponse> {
  const orgId = getSelectedOrganizationId()
  const qs = new URLSearchParams()
  qs.set('page', String(params.page ?? 1))
  qs.set('limit', String(params.limit ?? 10))
  if (orgId) qs.set('organization_id', orgId)

  const res = await fetch(`/api/users?${qs.toString()}`)
  if (!res.ok) throw new Error(`Failed (${res.status})`)
  return res.json()
}

// ============================================================================
// React Query Hooks
// ============================================================================

// Per-observer refresh knobs. The default (all undefined) preserves the original
// "fetch once, then hold" behavior for the analytics page; the sidebar credit
// indicator opts into light polling + focus refetch so the bar reflects usage
// without a reload. refetchInterval relies on TanStack's default
// refetchIntervalInBackground:false, so polling pauses on hidden tabs.
type AnalyticsOverviewRefreshOptions = {
  refetchInterval?: number | false
  refetchOnWindowFocus?: boolean
  staleTime?: number
  enabled?: boolean
}

// Param flips (period/page/offset) keep the previous table on screen instead
// of a skeleton flash — but only within the same org: observer-level
// previousData survives the org-switch purge, and the old tenant's rows must
// never paint under the new tenant's shell. The org id sits at a fixed index
// in each key family (analytics: 3, users: 2).
function orgGuardedPlaceholder<TData>(orgId: string | null, orgIndex: number) {
  return (previousData: TData | undefined, previousQuery?: { queryKey: readonly unknown[] }) =>
    previousQuery?.queryKey[orgIndex] === orgId ? previousData : undefined
}

export function useAnalyticsOverview(
  params: { limit?: number; offset?: number } = {},
  options: AnalyticsOverviewRefreshOptions = {}
) {
  const orgId = getSelectedOrganizationId()

  return useQuery({
    queryKey: dashboardKeys.analyticsOverview(orgId, params),
    queryFn: () => fetchAnalyticsOverview(params),
    // Never fire without an org — a param-less request 400s on the backend.
    // Callers in always-mounted surfaces pass a reactive enabled so the query
    // turns on the instant the org is known (see FooterCreditIndicator).
    enabled: options.enabled ?? !!orgId,
    staleTime: options.staleTime ?? 2 * 60 * 1000, // 2 minutes - analytics can change frequently
    gcTime: 10 * 60 * 1000, // 10 minutes cache
    refetchOnWindowFocus: options.refetchOnWindowFocus ?? false,
    // Paint the cached snapshot, revalidate silently when stale.
    refetchOnMount: true,
    refetchInterval: options.refetchInterval,
    placeholderData: orgGuardedPlaceholder<AnalyticsOverviewResponse>(orgId, 3),
  })
}

export function useAnalyticsLLMUsage(params: { limit?: number; offset?: number; period?: string } = {}) {
  const orgId = getSelectedOrganizationId()

  return useQuery({
    queryKey: dashboardKeys.analyticsLLMUsage(orgId, params),
    queryFn: () => fetchAnalyticsLLMUsage(params),
    enabled: !!orgId,
    staleTime: 2 * 60 * 1000,
    gcTime: 10 * 60 * 1000,
    refetchOnWindowFocus: false,
    refetchOnMount: true,
    placeholderData: orgGuardedPlaceholder<AnalyticsLLMUsageResponse>(orgId, 3),
  })
}

export function useAnalyticsTools(params: { limit?: number; offset?: number; period?: string } = {}) {
  const orgId = getSelectedOrganizationId()

  return useQuery({
    queryKey: dashboardKeys.analyticsTools(orgId, params),
    queryFn: () => fetchAnalyticsTools(params),
    enabled: !!orgId,
    staleTime: 2 * 60 * 1000,
    gcTime: 10 * 60 * 1000,
    refetchOnWindowFocus: false,
    refetchOnMount: true,
    placeholderData: orgGuardedPlaceholder<AnalyticsToolsResponse>(orgId, 3),
  })
}

export function useUsers(params: { page?: number; limit?: number } = {}) {
  const orgId = getSelectedOrganizationId()

  return useQuery({
    queryKey: dashboardKeys.users(orgId, params),
    queryFn: () => fetchUsers(params),
    enabled: !!orgId,
    staleTime: 2 * 60 * 1000,
    gcTime: 10 * 60 * 1000,
    refetchOnWindowFocus: false,
    refetchOnMount: true,
    placeholderData: orgGuardedPlaceholder<UsersResponse>(orgId, 2),
  })
}

// ============================================================================
// Imperative Prefetchers
// ============================================================================

// Params MUST mirror each consumer's defaults or the warmed key misses:
// OverviewPanel {limit:20, offset:0} · ToolsPanel {period:'7d'} ·
// LLMUsagePanel {limit:20, offset:0, period:'24h'} · Team tab {page:1, limit:10}.
const ANALYTICS_STALE_TIME = 2 * 60 * 1000

export function prefetchAnalyticsOverview(): void {
  const orgId = getSelectedOrganizationId()
  if (!orgId) return
  const params = { limit: 20, offset: 0 }
  void getQueryClient().prefetchQuery({
    queryKey: dashboardKeys.analyticsOverview(orgId, params),
    queryFn: () => fetchAnalyticsOverview(params),
    staleTime: ANALYTICS_STALE_TIME,
  })
}

export function prefetchAnalyticsTools(): void {
  const orgId = getSelectedOrganizationId()
  if (!orgId) return
  const params = { period: '7d' }
  void getQueryClient().prefetchQuery({
    queryKey: dashboardKeys.analyticsTools(orgId, params),
    queryFn: () => fetchAnalyticsTools(params),
    staleTime: ANALYTICS_STALE_TIME,
  })
}

export function prefetchAnalyticsLLMUsage(): void {
  const orgId = getSelectedOrganizationId()
  if (!orgId) return
  const params = { limit: 20, offset: 0, period: '24h' }
  void getQueryClient().prefetchQuery({
    queryKey: dashboardKeys.analyticsLLMUsage(orgId, params),
    queryFn: () => fetchAnalyticsLLMUsage(params),
    staleTime: ANALYTICS_STALE_TIME,
  })
}

export function prefetchUsers(): void {
  const orgId = getSelectedOrganizationId()
  if (!orgId) return
  const params = { page: 1, limit: 10 }
  void getQueryClient().prefetchQuery({
    queryKey: dashboardKeys.users(orgId, params),
    queryFn: () => fetchUsers(params),
    staleTime: ANALYTICS_STALE_TIME,
  })
}

// ============================================================================
// Invalidation Hooks
// ============================================================================

export function useInvalidateDashboard() {
  const queryClient = useQueryClient()

  return {
    invalidateAll: () => queryClient.invalidateQueries({ queryKey: dashboardKeys.all }),
    invalidateAnalytics: () => queryClient.invalidateQueries({ queryKey: dashboardKeys.analytics() }),
    invalidateUsers: () => {
      const orgId = getSelectedOrganizationId()
      queryClient.invalidateQueries({ queryKey: [...dashboardKeys.all, 'users', orgId] })
    },
  }
}
