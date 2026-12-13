// Schedule Types - Workflow Scheduling Feature

export type ScheduleType = 'interval' | 'cron'
export type RunStatus = 'pending' | 'running' | 'succeeded' | 'failed' | 'cancelled'
export type TriggeredBy = 'scheduler' | 'manual' | 'retry'

// Main Schedule interface
export interface Schedule {
  id: string
  workflow_id: string
  trigger_node_id?: string | null
  organization_id: string
  name: string
  description: string | null
  schedule_type: ScheduleType
  interval_seconds: number | null
  cron_expression: string | null
  timezone: string
  input: Record<string, any>
  config: Record<string, any>
  is_active: boolean
  next_run_at: string | null
  last_run_at: string | null
  last_run_status: RunStatus | null
  total_runs: number
  successful_runs: number
  failed_runs: number
  created_at: string
  updated_at: string
}

// Schedule Run (Execution History)
export interface ScheduleRun {
  id: string
  schedule_id: string
  workflow_id: string | null
  run_id: string | null
  thread_id: string | null
  scheduled_at: string
  started_at: string | null
  completed_at: string | null
  duration_seconds: number | null
  status: RunStatus
  error_message: string | null
  triggered_by: TriggeredBy
  deployment_id: string | null
  created_at: string
}

// Schedule Statistics
export interface ScheduleStats {
  period_days: number
  total_runs: number
  successful_runs: number
  failed_runs: number
  success_rate: number
  avg_duration_seconds: number | null
  min_duration_seconds: number | null
  max_duration_seconds: number | null
}

// Timezone Types
export interface TimezoneOption {
  value: string    // e.g., "Europe/Istanbul"
  label: string    // e.g., "Istanbul (Turkey)"
  offset: string   // e.g., "+03:00"
}

export interface TimezoneListResponse {
  popular: {
    [region: string]: TimezoneOption[]  // UTC, Europe, Americas, Asia, Middle_East, Other
  }
  all_timezones: string[]
}

// API Request Types
export interface CreateScheduleRequest {
  workflow_id: string
  name: string
  description?: string
  schedule_type: ScheduleType
  interval_seconds?: number
  cron_expression?: string
  timezone: string
  input?: Record<string, any>
  config?: Record<string, any>
}

export interface UpdateScheduleRequest {
  name?: string
  description?: string
  schedule_type?: ScheduleType
  interval_seconds?: number
  cron_expression?: string
  timezone?: string
  input?: Record<string, any>
  config?: Record<string, any>
}

// API Response Types
export interface ScheduleListResponse {
  schedules: Schedule[]
  total: number
  limit: number
  offset: number
}

export interface ScheduleRunsResponse {
  runs: ScheduleRun[]
  total: number
  limit: number
  offset: number
}

// API Query Parameters
export interface ListSchedulesParams {
  workflow_id?: string
  is_active?: boolean
  limit?: number
  offset?: number
}

export interface ListScheduleRunsParams {
  status?: RunStatus
  limit?: number
  offset?: number
}

export interface GetScheduleStatsParams {
  days?: number  // 1-90, default 7
}
