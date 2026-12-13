import { describe, expect, test } from 'bun:test'

import type { McpWorkflowCandidate } from '@/types/mcp-publishing'
import {
  candidateToWorkflowToolInput,
  toggleWorkflowCandidate,
} from './workflow-candidates'

const eligibleCandidate: McpWorkflowCandidate = {
  workflow_id: '11111111-1111-4111-8111-111111111111',
  name: 'Support triage',
  description: 'Triage incoming support requests',
  live_deployment_id: 'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa',
  live_deployment_version: '12',
  default_tool_name: 'support_triage',
  eligible: true,
  ineligible_reason: null,
  updated_at: '2026-07-22T00:00:00Z',
}

const ineligibleCandidate: McpWorkflowCandidate = {
  ...eligibleCandidate,
  workflow_id: '22222222-2222-4222-8222-222222222222',
  live_deployment_id: 'bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb',
  name: 'Draft-only workflow',
  eligible: false,
  ineligible_reason: 'The live deployment has an unsupported input schema.',
}

describe('MCP workflow candidate selection', () => {
  test('serializes only the workflow ID and supported mapping defaults', () => {
    expect(candidateToWorkflowToolInput(eligibleCandidate)).toEqual({
      workflow_id: eligibleCandidate.workflow_id,
      external_name: null,
      description_override: null,
      timeout_seconds: 120,
    })
    expect(candidateToWorkflowToolInput(eligibleCandidate)).not.toHaveProperty(
      'live_deployment_id'
    )
  })

  test('supports multiple eligible workflows without duplicates', () => {
    const first = toggleWorkflowCandidate([], eligibleCandidate, true)
    const duplicate = toggleWorkflowCandidate(first, eligibleCandidate, true)
    const secondCandidate = {
      ...eligibleCandidate,
      workflow_id: '33333333-3333-4333-8333-333333333333',
    }
    const second = toggleWorkflowCandidate(
      duplicate,
      secondCandidate,
      true
    )

    expect(second.map(tool => tool.workflow_id)).toEqual([
      eligibleCandidate.workflow_id,
      secondCandidate.workflow_id,
    ])
  })

  test('does not select ineligible workflows and supports deselection', () => {
    expect(toggleWorkflowCandidate([], ineligibleCandidate, true)).toEqual([])

    const selected = toggleWorkflowCandidate(
      [],
      eligibleCandidate,
      true
    )
    expect(
      toggleWorkflowCandidate(selected, eligibleCandidate, false)
    ).toEqual([])
  })
})
