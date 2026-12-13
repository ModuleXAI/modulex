import { useCallback, useRef, useState, useEffect, MutableRefObject } from 'react'
import type { Node as FlowNode, Edge as FlowEdge } from '@xyflow/react'
import type { BuilderDetailsResponse, FilesConfig, NodeFieldSpec, NodeTypeBase } from '@/lib/drafts/types'
import { isNoteNodeType, isTriggerNodeType } from '@/lib/workflow/node-capabilities'
import {
  filesFieldLabel,
  filesOperationDef,
  missingFilesFields,
} from '@/lib/workflow/files-node'

// Validation error type for detailed error reporting
export interface ValidationError {
  nodeId: string
  nodeName: string
  type: 'connection' | 'credential' | 'config' | 'orphaned'
  message: string
  action: 'open_peek' | 'focus_node'
  field?: string
  integrationName?: string
  code?: string
  severity?: 'error' | 'warning' | 'advice'
}

export interface ValidationResult {
  valid: boolean
  reason: string
  errors: ValidationError[]
}

interface UseWorkflowValidationOptions {
  /** Ref to current nodes */
  nodesRef: MutableRefObject<FlowNode[]>
  /** Ref to current edges */
  edgesRef: MutableRefObject<FlowEdge[]>
  /** Predicate: does the org have a credential for this integration? */
  hasCredentialForIntegration: (integrationName: string) => boolean
  /**
   * Builder catalog. The files node's required fields come from its served
   * `operations[]`, so without the catalog those nodes are simply not
   * validated here — guessing would risk blocking a config the backend accepts.
   */
  builderDetails: BuilderDetailsResponse | null
  /** Whether workflow is currently running */
  isRunning: boolean
  /** Ref to track initialization state */
  isInitializingRef: MutableRefObject<boolean>
  /** Debounce delay in ms (default: 500) */
  debounceMs?: number
}

interface UseWorkflowValidationReturn {
  /** Current validation errors */
  validationErrors: ValidationError[]
  /** Set validation errors directly */
  setValidationErrors: (errors: ValidationError[]) => void
  /** Validate workflow and return result */
  validateWorkflow: () => ValidationResult
  /** Trigger debounced validation (for structural changes) */
  triggerValidation: () => void
  /** Ref to trigger validation from other callbacks */
  triggerValidationRef: MutableRefObject<(() => void) | null>
}

function isMissingRequiredMetadataValue(spec: NodeFieldSpec, value: unknown): boolean {
  if (spec.input === 'llm') {
    if (!value || typeof value !== 'object' || Array.isArray(value)) return true
    const llm = value as Record<string, unknown>
    return !llm.integration_name || !llm.provider_id || !llm.model_id
  }
  if (value === null || value === undefined) return true
  if (typeof value === 'string') return value.trim().length === 0
  if (Array.isArray(value)) return value.length === 0
  if (typeof value === 'object') return Object.keys(value).length === 0
  return false
}

function missingRequiredMetadataFields(
  nodeType: string,
  nodeData: Record<string, unknown>,
  builderDetails: BuilderDetailsResponse | null,
): Array<{ field: string; spec: NodeFieldSpec }> {
  const definition = (builderDetails?.node_types as unknown as Record<string, NodeTypeBase | undefined>)?.[nodeType]
  if (!definition?.field_specs) return []
  const configKey = Object.keys(definition.default_schema || {}).find((key) => key.endsWith('_config')) || `${nodeType}_config`
  const config = nodeData[configKey] && typeof nodeData[configKey] === 'object'
    ? nodeData[configKey] as Record<string, unknown>
    : {}
  return Object.entries(definition.field_specs)
    .filter(([field, spec]) => spec.required && isMissingRequiredMetadataValue(spec, config[field] ?? spec.default))
    .map(([field, spec]) => ({ field, spec }))
}

/**
 * Hook to manage workflow validation logic.
 * Provides both immediate and debounced validation.
 */
export function useWorkflowValidation({
  nodesRef,
  edgesRef,
  hasCredentialForIntegration,
  builderDetails,
  isRunning,
  isInitializingRef,
  debounceMs = 500,
}: UseWorkflowValidationOptions): UseWorkflowValidationReturn {
  const [validationErrors, setValidationErrors] = useState<ValidationError[]>([])
  const validationDebounceRef = useRef<NodeJS.Timeout | null>(null)
  const triggerValidationRef = useRef<(() => void) | null>(null)

  // Helper function to get all targets from an edge
  const getEdgeTargets = useCallback((edge: FlowEdge): string[] => {
    const targets: string[] = []

    // Direct target
    if (edge.target) {
      targets.push(edge.target)
    }

    // Route map targets (for conditional edges with target: null)
    if (edge.data?.route_map) {
      Object.values(edge.data.route_map as Record<string, unknown>).forEach((target) => {
        if (target && typeof target === 'string') {
          targets.push(target)
        }
      })
    }

    // Condition branches targets (for conditional edges in schema format)
    const condition = edge.data?.condition as { branches?: Array<{ target?: string }>; default?: string } | undefined
    if (condition?.branches) {
      condition.branches.forEach((branch) => {
        if (branch.target && typeof branch.target === 'string') {
          targets.push(branch.target)
        }
      })
    }

    // Condition default target
    if (condition?.default) {
      targets.push(condition.default)
    }

    return targets
  }, [])

  // Main validation function
  const validateWorkflow = useCallback((): ValidationResult => {
    const currentNodes = nodesRef.current
    const currentEdges = edgesRef.current
    const errors: ValidationError[] = []

    const regularNodes = currentNodes.filter(node => {
      const nodeType = node.data.nodeType || node.type
      return node.id !== '__start__' && !isNoteNodeType(nodeType)
    })
    const triggerNodes = regularNodes.filter(node => isTriggerNodeType(node.data.nodeType || node.type))
    const executableNodes = regularNodes.filter(node => !isTriggerNodeType(node.data.nodeType || node.type))

    // 1. Check if there's at least one node besides start
    if (regularNodes.length === 0) {
      return {
        valid: false,
        reason: 'Workflow must have at least one node',
        errors: []
      }
    }

    // 2. Check if start node has outgoing connections
    const startEdges = currentEdges.filter(edge => edge.source === '__start__')
    if (triggerNodes.length === 0 && startEdges.length === 0) {
      return {
        valid: false,
        reason: 'Start node must be connected to at least one node',
        errors: [{
          nodeId: '__start__',
          nodeName: 'Start',
          type: 'connection',
          message: 'Start node needs an outgoing connection',
          action: 'focus_node'
        }]
      }
    }

    // 3. Check for orphaned nodes (nodes not connected to the workflow)
    const regularEdges = currentEdges.filter(e => e.source !== '__start__')

    // Find all nodes reachable from start
    const reachableFromStart = new Set<string>()
    const entryEdges = triggerNodes.length > 0
      ? currentEdges.filter((edge) => triggerNodes.some((trigger) => trigger.id === edge.source))
      : startEdges
    const queue: string[] = triggerNodes.length > 0
      ? triggerNodes.map((trigger) => trigger.id)
      : entryEdges.flatMap(e => getEdgeTargets(e))
    entryEdges.forEach(e => {
      if (e.target) {
        queue.push(e.target)
      }
    })

    while (queue.length > 0) {
      const current = queue.shift()!
      if (reachableFromStart.has(current)) continue

      reachableFromStart.add(current)

      regularEdges
        .filter(e => e.source === current)
        .forEach(e => {
          const targets = getEdgeTargets(e)
          targets.forEach(target => {
            if (!reachableFromStart.has(target)) {
              queue.push(target)
            }
          })
          if (e.target && !reachableFromStart.has(e.target)) {
            queue.push(e.target)
          }
        })
    }

    // Check if all regular nodes are reachable from start
    const orphanedNodes = executableNodes.filter(node => !reachableFromStart.has(node.id))

    orphanedNodes.forEach(node => {
      const nodeData = node.data as Record<string, unknown>
      errors.push({
        nodeId: node.id,
        nodeName: String(nodeData.label || node.id),
        type: 'orphaned',
        message: 'Node is not connected to the workflow',
        action: 'focus_node'
      })
    })

    // 4. Check for missing credentials
    for (const node of regularNodes) {
      const nodeType = node.data.nodeType as string
      const nodeData = node.data as Record<string, unknown>
      const nodeName = String(nodeData.label || node.id)

      for (const { field, spec } of missingRequiredMetadataFields(nodeType, nodeData, builderDetails)) {
        const label = field.replace(/_/g, ' ').replace(/\b\w/g, (letter) => letter.toUpperCase())
        errors.push({
          nodeId: node.id,
          nodeName,
          type: 'config',
          message: spec.input === 'llm' ? 'Model not selected' : `${label} is required`,
          action: 'open_peek',
          field,
        })
      }

      // Check LLM and Agent nodes for LLM credentials
      if (nodeType === 'llm' || nodeType === 'agent') {
        const config = nodeData[`${nodeType}_config`] as Record<string, unknown> | undefined
        const llmConfig = config?.llm as Record<string, unknown> | undefined
        const integrationName = llmConfig?.integration_name as string | undefined

        if (integrationName && !hasCredentialForIntegration(integrationName)) {
          errors.push({
            nodeId: node.id,
            nodeName,
            type: 'credential',
            message: `Requires ${integrationName} credentials`,
            action: 'open_peek',
            field: 'credentials',
            integrationName
          })
        }
      }

      // Check Tool nodes for tool credentials
      if (nodeType === 'tool') {
        const toolConfig = (nodeData.tool_config as Record<string, unknown>)?.tool as Record<string, unknown> | undefined
        const integrationName = toolConfig?.integration_name as string | undefined

        if (integrationName && !hasCredentialForIntegration(integrationName)) {
          errors.push({
            nodeId: node.id,
            nodeName,
            type: 'credential',
            message: `Requires ${integrationName} credentials`,
            action: 'open_peek',
            field: 'credentials',
            integrationName
          })
        }
      }

      // Check Agent nodes for tool credentials
      if (nodeType === 'agent') {
        const agentConfig = nodeData.agent_config as Record<string, unknown> | undefined
        const agentTools = (agentConfig?.tools || []) as Array<{ integration_name?: string }>
        for (const tool of agentTools) {
          if (tool.integration_name && !hasCredentialForIntegration(tool.integration_name)) {
            errors.push({
              nodeId: node.id,
              nodeName,
              type: 'credential',
              message: `Requires ${tool.integration_name} credentials`,
              action: 'open_peek',
              field: 'tools',
              integrationName: tool.integration_name
            })
            break // Only add one error per node for agent tools
          }
        }
      }

      // LLM Router: a model with credentials, and at least one route. Both are
      // backend hard-rejects since the conditional split, so catching them here
      // turns a save-time 422 into a "Needs setup" chip.
      if (nodeType === 'llm_router') {
        const routerConfig = nodeData.llm_router_config as
          | { llm?: { integration_name?: string; model_id?: string | null }; routes?: Record<string, string> }
          | undefined
        const integrationName = routerConfig?.llm?.integration_name

        if (!integrationName || !routerConfig?.llm?.model_id) {
          errors.push({
            nodeId: node.id,
            nodeName,
            type: 'config',
            message: 'Model not selected',
            action: 'open_peek',
            field: 'model'
          })
        } else if (!hasCredentialForIntegration(integrationName)) {
          errors.push({
            nodeId: node.id,
            nodeName,
            type: 'credential',
            message: `Requires ${integrationName} credentials`,
            action: 'open_peek',
            field: 'credentials',
            integrationName
          })
        }

        if (Object.keys(routerConfig?.routes || {}).length === 0) {
          errors.push({
            nodeId: node.id,
            nodeName,
            type: 'config',
            message: 'No routes configured',
            action: 'open_peek',
            field: 'routes'
          })
        }
      }

      // If/Else: the backend rejects a node with neither expression_branches
      // nor a raw expression.
      if (nodeType === 'if_else') {
        const ifElseConfig = nodeData.if_else_config as
          | { expression_branches?: unknown[]; expression?: string }
          | undefined
        const branchCount = ifElseConfig?.expression_branches?.length ?? 0
        if (branchCount === 0 && !ifElseConfig?.expression?.trim()) {
          errors.push({
            nodeId: node.id,
            nodeName,
            type: 'config',
            message: 'No conditions configured',
            action: 'open_peek',
            field: 'branches'
          })
        }
      }

      // Pre-split routing node in LLM mode — same credential check, legacy shape.
      if (nodeType === 'conditional') {
        const condConfig = nodeData.conditional_config as { condition_type?: string; llm?: { integration_name?: string } } | undefined
        if (condConfig?.condition_type === 'llm') {
          const integrationName = condConfig?.llm?.integration_name
          if (integrationName && !hasCredentialForIntegration(integrationName)) {
            errors.push({
              nodeId: node.id,
              nodeName,
              type: 'credential',
              message: `Requires ${integrationName} credentials`,
              action: 'open_peek',
              field: 'credentials',
              integrationName
            })
          }
        }
      }

      // Check Knowledge nodes for knowledge base selection
      if (nodeType === 'knowledge') {
        const knowledgeConfig = nodeData.knowledge_config as { credential_id?: string; query?: string } | undefined
        if (!knowledgeConfig?.credential_id) {
          errors.push({
            nodeId: node.id,
            nodeName,
            type: 'config',
            message: 'Knowledge base not selected',
            action: 'open_peek',
            field: 'knowledge_base'
          })
        }
        if (knowledgeConfig?.credential_id && !knowledgeConfig?.query) {
          errors.push({
            nodeId: node.id,
            nodeName,
            type: 'config',
            message: 'Query not configured',
            action: 'open_peek',
            field: 'query'
          })
        }
      }

      // Files nodes: which fields an operation requires is served, not declared
      // here — the same array the config panel renders from.
      if (nodeType === 'files') {
        const filesConfig = nodeData.files_config as FilesConfig | undefined
        if (!filesConfig?.operation) {
          errors.push({
            nodeId: node.id,
            nodeName,
            type: 'config',
            message: 'Operation not selected',
            action: 'open_peek',
            field: 'operation'
          })
        } else {
          const definition = filesOperationDef(builderDetails, filesConfig.operation)
          for (const field of missingFilesFields(filesConfig, definition)) {
            errors.push({
              nodeId: node.id,
              nodeName,
              type: 'config',
              message: `${filesFieldLabel(field)} not configured`,
              action: 'open_peek',
              field
            })
          }
        }
      }
    }

    // Return result
    if (errors.length > 0) {
      const firstError = errors[0]
      return {
        valid: false,
        reason: errors.length === 1
          ? `${firstError.nodeName}: ${firstError.message}`
          : `${errors.length} issues found`,
        errors
      }
    }

    return {
      valid: true,
      reason: 'Workflow is valid and ready to run',
      errors: []
    }
  }, [nodesRef, edgesRef, hasCredentialForIntegration, builderDetails, getEdgeTargets])

  // Debounced validation trigger
  const triggerDebouncedValidation = useCallback(() => {
    // Skip during initialization or if workflow is running
    if (isInitializingRef.current || isRunning) return

    // Clear any existing timeout
    if (validationDebounceRef.current) {
      clearTimeout(validationDebounceRef.current)
    }

    // Set new debounced validation
    validationDebounceRef.current = setTimeout(() => {
      const result = validateWorkflow()
      setValidationErrors(result.errors)
    }, debounceMs)
  }, [validateWorkflow, isRunning, isInitializingRef, debounceMs])

  // Keep trigger ref in sync
  useEffect(() => {
    triggerValidationRef.current = triggerDebouncedValidation
  }, [triggerDebouncedValidation])

  // Cleanup on unmount
  useEffect(() => {
    return () => {
      if (validationDebounceRef.current) {
        clearTimeout(validationDebounceRef.current)
      }
    }
  }, [])

  return {
    validationErrors,
    setValidationErrors,
    validateWorkflow,
    triggerValidation: triggerDebouncedValidation,
    triggerValidationRef,
  }
}
