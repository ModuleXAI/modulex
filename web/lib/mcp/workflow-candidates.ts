import type {
  CreateMcpWorkflowToolInput,
  McpWorkflowCandidate,
} from '@/types/mcp-publishing'

export function candidateToWorkflowToolInput(
  candidate: McpWorkflowCandidate
): CreateMcpWorkflowToolInput {
  return {
    workflow_id: candidate.workflow_id,
    external_name: null,
    description_override: null,
    timeout_seconds: 120,
  }
}

export function toggleWorkflowCandidate(
  value: CreateMcpWorkflowToolInput[],
  candidate: McpWorkflowCandidate,
  selected: boolean
): CreateMcpWorkflowToolInput[] {
  if (!candidate.eligible) return value
  if (!selected) {
    return value.filter(tool => tool.workflow_id !== candidate.workflow_id)
  }
  if (value.some(tool => tool.workflow_id === candidate.workflow_id)) {
    return value
  }
  return [...value, candidateToWorkflowToolInput(candidate)]
}
