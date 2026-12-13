// Workflow Run Types — durable workflow-run history
// Backing endpoints (staging): GET /workflow-runs, GET /workflow-runs/{id}
// Org-scoped server-side; newest-first by created_at.

export type WorkflowRunStatus =
  | 'pending'
  | 'running'
  | 'succeeded'
  | 'failed'
  | 'cancelled'
  | 'interrupted'
  | 'skipped'

export type WorkflowRunTriggerType = 'manual' | 'api_key' | 'scheduled' | 'composer'

// Light list row (preview-optimized — no heavy input/output JSONB).
export interface WorkflowRunListItem {
  id: string // PK — use this for the detail call
  run_id: string // executor run id (uuid4 ad-hoc / sched_… scheduled)
  workflow_id: string | null // null for ad-hoc/schema runs
  trigger_type: WorkflowRunTriggerType
  is_ad_hoc: boolean // true = ran an inline/canvas schema (builder "Run") → "Test run"
  status: WorkflowRunStatus
  started_at: string | null // null if never started (pending/skipped)
  completed_at: string | null
  duration_seconds: number | null
  error_message: string | null
  created_at: string // the sort key (always present)
  has_output: boolean // does the detail have an output_summary?
}

// Size-capped output marker (output exceeded the storage cap, >64KB).
export interface WorkflowRunTruncatedOutput {
  truncated: true
  original_size: number
  kept_keys: string[]
}

// output_summary is one of:
//  - a JSON object, e.g. { final_node, output } for a completed run
//  - the truncated marker above (WorkflowRunTruncatedOutput)
//  - null (no output — matches has_output: false)
export type WorkflowRunOutputSummary = Record<string, unknown> | null

// input_snapshot is the JSON input captured at execution time, or null.
export type WorkflowRunInputSnapshot = Record<string, unknown> | null

// Full record (detail) — includes the heavy input/output snapshots.
export interface WorkflowRunDetail {
  id: string
  run_id: string
  organization_id: string
  workflow_id: string | null
  trigger_type: WorkflowRunTriggerType
  is_ad_hoc: boolean // true = ran an inline/canvas schema (builder "Run") → "Test run"
  status: WorkflowRunStatus
  user_id: string | null // triggering user (null for system/scheduled)
  api_key_id: string | null // set when trigger_type=api_key
  schedule_id: string | null // set when trigger_type=scheduled
  composer_chat_id: string | null // reserved (composer test-runs, future)
  thread_id: string | null
  chat_id: string | null
  deployment_id: string | null // which deployment/version ran
  started_at: string | null
  completed_at: string | null
  duration_seconds: number | null
  error_message: string | null
  input_snapshot: WorkflowRunInputSnapshot
  output_summary: WorkflowRunOutputSummary
  created_at: string
  updated_at: string
}

export interface WorkflowRunListResponse {
  runs: WorkflowRunListItem[]
  has_more: boolean // another page exists past offset+limit (replaced `total` — BE dropped the COUNT)
  limit: number
  offset: number
}

export interface ListWorkflowRunsParams {
  workflow_id?: string
  status?: WorkflowRunStatus
  trigger_type?: WorkflowRunTriggerType
  limit?: number
  offset?: number
}

// Narrow an output_summary to the size-capped marker.
export function isTruncatedOutput(summary: unknown): summary is WorkflowRunTruncatedOutput {
  return (
    !!summary &&
    typeof summary === 'object' &&
    (summary as Record<string, unknown>).truncated === true
  )
}
