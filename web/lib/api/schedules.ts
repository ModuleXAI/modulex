// Modified for the self-hosted version of ModuleX.

import { publicApi } from '@/lib/backend'
import { getCachedAuthToken } from '@/lib/auth/token-cache'
import type {
  Schedule,
  ScheduleRun,
  ScheduleStats,
  ScheduleListResponse,
  ScheduleRunsResponse,
  CreateScheduleRequest,
  UpdateScheduleRequest,
  ListSchedulesParams,
  ListScheduleRunsParams,
  GetScheduleStatsParams,
  TimezoneListResponse,
  TimezoneOption,
} from '@/types/schedules'
import { getSelectedOrganizationId } from '@/lib/utils/organization'

// Generic response handler
async function handleResponse<T>(response: Response): Promise<T> {
  if (!response.ok) {
    const errorData = await response.json().catch(() => ({ detail: 'Unknown error' }))
    throw new Error(errorData.detail || errorData.message || `HTTP ${response.status}: ${response.statusText}`)
  }

  if (response.status === 204) {
    return null as T
  }

  return response.json()
}

// Timezone cache
let timezonesCache: TimezoneListResponse | null = null
let timezonesFetchPromise: Promise<TimezoneListResponse> | null = null

export const schedulesAPI = {
  /**
   * List schedules for the organization
   * GET /schedules
   */
  async list(params?: ListSchedulesParams): Promise<ScheduleListResponse> {
    const organizationId = getSelectedOrganizationId()
    if (!organizationId) {
      throw new Error('No organization selected')
    }

    const token = await getCachedAuthToken()
    if (!token) {
      throw new Error('Not authenticated')
    }

    const modulexServerUrl = publicApi()
    if (!modulexServerUrl) {
      throw new Error('Backend URL not configured')
    }

    const queryParams = new URLSearchParams()
    if (params?.workflow_id) queryParams.append('workflow_id', params.workflow_id)
    if (params?.is_active !== undefined) queryParams.append('is_active', String(params.is_active))
    if (params?.limit) queryParams.append('limit', String(params.limit))
    if (params?.offset) queryParams.append('offset', String(params.offset))

    const queryString = queryParams.toString()
    const url = `${modulexServerUrl}/schedules${queryString ? `?${queryString}` : ''}`

    const response = await fetch(url, {
      method: 'GET',
      headers: {
        'X-Organization-ID': organizationId,
        'Authorization': `Bearer ${token}`,
        'Content-Type': 'application/json',
      },
    })

    return handleResponse<ScheduleListResponse>(response)
  },

  /**
   * Create a new schedule
   * POST /schedules
   */
  async create(data: CreateScheduleRequest): Promise<Schedule> {
    const organizationId = getSelectedOrganizationId()
    if (!organizationId) {
      throw new Error('No organization selected')
    }

    const token = await getCachedAuthToken()
    if (!token) {
      throw new Error('Not authenticated')
    }

    const modulexServerUrl = publicApi()
    if (!modulexServerUrl) {
      throw new Error('Backend URL not configured')
    }

    const response = await fetch(`${modulexServerUrl}/schedules`, {
      method: 'POST',
      headers: {
        'X-Organization-ID': organizationId,
        'Authorization': `Bearer ${token}`,
        'Content-Type': 'application/json',
      },
      body: JSON.stringify(data),
    })

    return handleResponse<Schedule>(response)
  },

  /**
   * Get schedule by ID
   * GET /schedules/{schedule_id}
   */
  async get(scheduleId: string): Promise<Schedule> {
    const organizationId = getSelectedOrganizationId()
    if (!organizationId) {
      throw new Error('No organization selected')
    }

    const token = await getCachedAuthToken()
    if (!token) {
      throw new Error('Not authenticated')
    }

    const modulexServerUrl = publicApi()
    if (!modulexServerUrl) {
      throw new Error('Backend URL not configured')
    }

    const response = await fetch(`${modulexServerUrl}/schedules/${scheduleId}`, {
      method: 'GET',
      headers: {
        'X-Organization-ID': organizationId,
        'Authorization': `Bearer ${token}`,
        'Content-Type': 'application/json',
      },
    })

    return handleResponse<Schedule>(response)
  },

  /**
   * Update a schedule
   * PUT /schedules/{schedule_id}
   */
  async update(scheduleId: string, data: UpdateScheduleRequest): Promise<Schedule> {
    const organizationId = getSelectedOrganizationId()
    if (!organizationId) {
      throw new Error('No organization selected')
    }

    const token = await getCachedAuthToken()
    if (!token) {
      throw new Error('Not authenticated')
    }

    const modulexServerUrl = publicApi()
    if (!modulexServerUrl) {
      throw new Error('Backend URL not configured')
    }

    const response = await fetch(`${modulexServerUrl}/schedules/${scheduleId}`, {
      method: 'PUT',
      headers: {
        'X-Organization-ID': organizationId,
        'Authorization': `Bearer ${token}`,
        'Content-Type': 'application/json',
      },
      body: JSON.stringify(data),
    })

    return handleResponse<Schedule>(response)
  },

  /**
   * Delete a schedule
   * DELETE /schedules/{schedule_id}
   */
  async delete(scheduleId: string): Promise<{ message: string }> {
    const organizationId = getSelectedOrganizationId()
    if (!organizationId) {
      throw new Error('No organization selected')
    }

    const token = await getCachedAuthToken()
    if (!token) {
      throw new Error('Not authenticated')
    }

    const modulexServerUrl = publicApi()
    if (!modulexServerUrl) {
      throw new Error('Backend URL not configured')
    }

    const response = await fetch(`${modulexServerUrl}/schedules/${scheduleId}`, {
      method: 'DELETE',
      headers: {
        'X-Organization-ID': organizationId,
        'Authorization': `Bearer ${token}`,
        'Content-Type': 'application/json',
      },
    })

    return handleResponse<{ message: string }>(response)
  },

  /**
   * Pause a schedule
   * POST /schedules/{schedule_id}/pause
   */
  async pause(scheduleId: string): Promise<Schedule> {
    const organizationId = getSelectedOrganizationId()
    if (!organizationId) {
      throw new Error('No organization selected')
    }

    const token = await getCachedAuthToken()
    if (!token) {
      throw new Error('Not authenticated')
    }

    const modulexServerUrl = publicApi()
    if (!modulexServerUrl) {
      throw new Error('Backend URL not configured')
    }

    const response = await fetch(`${modulexServerUrl}/schedules/${scheduleId}/pause`, {
      method: 'POST',
      headers: {
        'X-Organization-ID': organizationId,
        'Authorization': `Bearer ${token}`,
        'Content-Type': 'application/json',
      },
    })

    return handleResponse<Schedule>(response)
  },

  /**
   * Resume a schedule
   * POST /schedules/{schedule_id}/resume
   */
  async resume(scheduleId: string): Promise<Schedule> {
    const organizationId = getSelectedOrganizationId()
    if (!organizationId) {
      throw new Error('No organization selected')
    }

    const token = await getCachedAuthToken()
    if (!token) {
      throw new Error('Not authenticated')
    }

    const modulexServerUrl = publicApi()
    if (!modulexServerUrl) {
      throw new Error('Backend URL not configured')
    }

    const response = await fetch(`${modulexServerUrl}/schedules/${scheduleId}/resume`, {
      method: 'POST',
      headers: {
        'X-Organization-ID': organizationId,
        'Authorization': `Bearer ${token}`,
        'Content-Type': 'application/json',
      },
    })

    return handleResponse<Schedule>(response)
  },

  /**
   * Get schedule runs (execution history)
   * GET /schedules/{schedule_id}/runs
   */
  async getRuns(scheduleId: string, params?: ListScheduleRunsParams): Promise<ScheduleRunsResponse> {
    const organizationId = getSelectedOrganizationId()
    if (!organizationId) {
      throw new Error('No organization selected')
    }

    const token = await getCachedAuthToken()
    if (!token) {
      throw new Error('Not authenticated')
    }

    const modulexServerUrl = publicApi()
    if (!modulexServerUrl) {
      throw new Error('Backend URL not configured')
    }

    const queryParams = new URLSearchParams()
    if (params?.status) queryParams.append('status', params.status)
    if (params?.limit) queryParams.append('limit', String(params.limit))
    if (params?.offset) queryParams.append('offset', String(params.offset))

    const queryString = queryParams.toString()
    const url = `${modulexServerUrl}/schedules/${scheduleId}/runs${queryString ? `?${queryString}` : ''}`

    const response = await fetch(url, {
      method: 'GET',
      headers: {
        'X-Organization-ID': organizationId,
        'Authorization': `Bearer ${token}`,
        'Content-Type': 'application/json',
      },
    })

    return handleResponse<ScheduleRunsResponse>(response)
  },

  /**
   * Get schedule statistics
   * GET /schedules/{schedule_id}/runs/stats
   */
  async getStats(scheduleId: string, params?: GetScheduleStatsParams): Promise<ScheduleStats> {
    const organizationId = getSelectedOrganizationId()
    if (!organizationId) {
      throw new Error('No organization selected')
    }

    const token = await getCachedAuthToken()
    if (!token) {
      throw new Error('Not authenticated')
    }

    const modulexServerUrl = publicApi()
    if (!modulexServerUrl) {
      throw new Error('Backend URL not configured')
    }

    const queryParams = new URLSearchParams()
    if (params?.days) queryParams.append('days', String(params.days))

    const queryString = queryParams.toString()
    const url = `${modulexServerUrl}/schedules/${scheduleId}/runs/stats${queryString ? `?${queryString}` : ''}`

    const response = await fetch(url, {
      method: 'GET',
      headers: {
        'X-Organization-ID': organizationId,
        'Authorization': `Bearer ${token}`,
        'Content-Type': 'application/json',
      },
    })

    return handleResponse<ScheduleStats>(response)
  },

  /**
   * Retry a failed run
   * POST /schedules/{schedule_id}/runs/{run_id}/retry
   */
  async retryRun(scheduleId: string, runId: string): Promise<{ message: string; original_run_id: string }> {
    const organizationId = getSelectedOrganizationId()
    if (!organizationId) {
      throw new Error('No organization selected')
    }

    const token = await getCachedAuthToken()
    if (!token) {
      throw new Error('Not authenticated')
    }

    const modulexServerUrl = publicApi()
    if (!modulexServerUrl) {
      throw new Error('Backend URL not configured')
    }

    const response = await fetch(`${modulexServerUrl}/schedules/${scheduleId}/runs/${runId}/retry`, {
      method: 'POST',
      headers: {
        'X-Organization-ID': organizationId,
        'Authorization': `Bearer ${token}`,
        'Content-Type': 'application/json',
      },
    })

    return handleResponse<{ message: string; original_run_id: string }>(response)
  },
}

export const timezonesAPI = {
  /**
   * Get all timezones (with caching)
   * GET /system/timezones
   */
  async list(): Promise<TimezoneListResponse> {
    // Return cached data if available
    if (timezonesCache) {
      return timezonesCache
    }

    // Return existing promise if fetch is in progress
    if (timezonesFetchPromise) {
      return timezonesFetchPromise
    }

    // Create fetch promise
    timezonesFetchPromise = this._fetchTimezones()

    try {
      timezonesCache = await timezonesFetchPromise
      return timezonesCache
    } finally {
      timezonesFetchPromise = null
    }
  },

  /**
   * Internal method to fetch timezones from API
   * @private
   */
  async _fetchTimezones(): Promise<TimezoneListResponse> {
    const modulexServerUrl = publicApi()
    if (!modulexServerUrl) {
      throw new Error('Backend URL not configured')
    }

    const response = await fetch(`${modulexServerUrl}/system/timezones`, {
      method: 'GET',
      headers: {
        'Content-Type': 'application/json',
      },
    })

    return handleResponse<TimezoneListResponse>(response)
  },

  /**
   * Search timezones
   * GET /system/timezones/search
   */
  async search(query: string, limit: number = 20): Promise<TimezoneOption[]> {
    const modulexServerUrl = publicApi()
    if (!modulexServerUrl) {
      throw new Error('Backend URL not configured')
    }

    const queryParams = new URLSearchParams()
    queryParams.append('q', query)
    queryParams.append('limit', String(limit))

    const response = await fetch(`${modulexServerUrl}/system/timezones/search?${queryParams.toString()}`, {
      method: 'GET',
      headers: {
        'Content-Type': 'application/json',
      },
    })

    return handleResponse<TimezoneOption[]>(response)
  },

  /**
   * Clear the timezone cache
   */
  clearCache() {
    timezonesCache = null
    timezonesFetchPromise = null
  },
}
