// Modified for the self-hosted version of ModuleX.
import { useCallback, useRef, useState, MutableRefObject, Dispatch, SetStateAction } from 'react'
import type { Node as FlowNode, Edge as FlowEdge } from '@xyflow/react'
import { workflowsAPI } from '@/lib/api/workflows'
import { toast } from 'sonner'
import { track } from '@/lib/analytics'
import { isWorkspaceLimitError } from '@/lib/api/limit-error'
import {
  handleWorkspaceLimit,
  notifyRateLimited,
} from '@/lib/limits/notice'
import { useRateLimitStore } from '@/stores/rate-limit-store'
import { diagnosticsFromPayload, type WorkflowDiagnostic } from '@/lib/workflow/container-diagnostics'
import { isNoteNodeType, isTriggerNodeType } from '@/lib/workflow/node-capabilities'

// Maximum SSE events to keep in circular buffer
const MAX_SSE_EVENTS = 100

export type ExecutionState = Record<string, 'pending' | 'running' | 'completed' | 'error'>

export interface InterruptData {
  nodeId: string
  threadId: string
  message: string
  resumeSchema?: any
  examples?: any
  data?: any
}

export interface ErrorDialogData {
  show: boolean
  error: string
  /**
   * Stable machine-readable code from the failing node's `node_error` frame.
   * Lets the dialog show real guidance instead of the backend's raw prose.
   */
  errorCode?: string | null
  errorNode?: string
  /** Executor run id (from POST /workflows/run) of the run that failed. */
  runId?: string
  sseEvents: Array<{ type: string; data: any; timestamp: Date }>
  diagnostics?: WorkflowDiagnostic[]
}

interface UseWorkflowExecutionOptions {
  /** Ref to function to get the current workflow schema from DB */
  getDBSchemaRef: MutableRefObject<(() => { workflow: any } | null) | null>
  /**
   * Open workflow id. Used to attribute an ad-hoc builder run to the saved
   * workflow so it appears in that workflow's Runs panel. Omitted/'new' for an
   * unsaved canvas → run stays un-attributed (workflow_id NULL), as before.
   */
  workflowId?: string
}

interface UseWorkflowExecutionReturn {
  // Running state
  isRunning: boolean
  runId: string | null
  executionState: ExecutionState
  nodeOutputs: Record<string, any>
  threadId: string | null

  // Interrupt state
  interruptData: InterruptData | null
  isResuming: boolean
  interruptFormValues: Record<string, any>
  setInterruptFormValues: Dispatch<SetStateAction<Record<string, any>>>
  showOptionalFields: boolean
  setShowOptionalFields: Dispatch<SetStateAction<boolean>>

  // Run dialog state
  showRunDialog: boolean
  setShowRunDialog: Dispatch<SetStateAction<boolean>>
  runInput: Record<string, string>
  setRunInput: Dispatch<SetStateAction<Record<string, string>>>

  // Error dialog state
  errorDialogData: ErrorDialogData
  setErrorDialogData: Dispatch<SetStateAction<ErrorDialogData>>

  // Actions
  handleRunWorkflow: (nodes: FlowNode[], edges: FlowEdge[], triggerNodeId?: string) => Promise<void>
  handleStopWorkflow: () => Promise<void>
  handleInterruptSubmit: (formValues: Record<string, any>) => Promise<void>
  resetExecutionState: () => void

  // EventSource ref for external cleanup
  eventSourceRef: MutableRefObject<EventSource | null>
}

/**
 * Hook to manage workflow execution state and SSE event handling.
 * Handles run/stop/resume operations and tracks node execution progress.
 */
export function useWorkflowExecution({
  getDBSchemaRef,
  workflowId,
}: UseWorkflowExecutionOptions): UseWorkflowExecutionReturn {
  // Running workflow state
  const [isRunning, setIsRunning] = useState(false)
  const [runId, setRunId] = useState<string | null>(null)
  const [executionState, setExecutionState] = useState<ExecutionState>({})
  const [nodeOutputs, setNodeOutputs] = useState<Record<string, any>>({})
  const [threadId, setThreadId] = useState<string | null>(null)

  // Run dialog state
  const [showRunDialog, setShowRunDialog] = useState(false)
  const [runInput, setRunInput] = useState<Record<string, string>>({})

  // Error dialog state
  const [errorDialogData, setErrorDialogData] = useState<ErrorDialogData>({
    show: false,
    error: '',
    sseEvents: [],
  })

  // Interrupt state
  const [interruptData, setInterruptData] = useState<InterruptData | null>(null)
  const [isResuming, setIsResuming] = useState(false)
  const [interruptFormValues, setInterruptFormValues] = useState<Record<string, any>>({})
  const [showOptionalFields, setShowOptionalFields] = useState(false)

  // Refs for SSE handling
  const eventSourceRef = useRef<EventSource | null>(null)
  const sseEventsRef = useRef<Array<{ type: string; data: any; timestamp: Date }>>([])
  const sseEventsIndexRef = useRef(0)
  // Per-node `code` from each node_error frame. The terminal 'error' frame
  // carries the prose but not the code, so it has to be captured per node —
  // a run can emit several node_error frames and only some carry a code.
  const nodeErrorCodesRef = useRef<Record<string, string | null>>({})

  // Get SSE events in order from circular buffer
  const getSseEventsInOrder = useCallback(() => {
    const events = sseEventsRef.current
    const index = sseEventsIndexRef.current
    if (events.length < MAX_SSE_EVENTS) {
      return [...events]
    }
    return [...events.slice(index), ...events.slice(0, index)]
  }, [])

  // Reset execution state (useful when switching workflows)
  const resetExecutionState = useCallback(() => {
    setIsRunning(false)
    setExecutionState({})
    setNodeOutputs({})
    setInterruptData(null)
    setInterruptFormValues({})
    setShowOptionalFields(false)
  }, [])

  // Handle run workflow
  const handleRunWorkflow = useCallback(async (nodes: FlowNode[], edges: FlowEdge[], triggerNodeId?: string) => {
    const schema = getDBSchemaRef.current?.()
    if (!schema) return

    // Honor an active rate-limit window — refuse to start a new run until it elapses.
    const rateLimited = useRateLimitStore.getState().remainingSeconds()
    if (rateLimited > 0) {
      notifyRateLimited(rateLimited)
      return
    }

    try {
      setIsRunning(true)
      setShowRunDialog(false)

      // Reset execution state - set all nodes to pending and clear outputs
      const initialState: ExecutionState = {}
      nodes.forEach(node => {
        const nodeType = node.data.nodeType || node.type
        if (node.id !== '__start__' && !isNoteNodeType(nodeType) && !isTriggerNodeType(nodeType)) {
          initialState[node.id] = 'pending'
        }
      })
      setExecutionState(initialState)
      setNodeOutputs({})
      sseEventsRef.current = []
      sseEventsIndexRef.current = 0
      nodeErrorCodesRef.current = {}

      // Parse input values based on their defined types in state_schema
      const parsedInput: Record<string, any> = {}
      const stateFields = schema.workflow.state_schema?.fields || {}

      Object.entries(runInput).forEach(([key, value]) => {
        const fieldType = stateFields[key]?.type

        if (typeof value !== 'string') {
          parsedInput[key] = value
          return
        }

        try {
          switch (fieldType) {
            case 'string':
              parsedInput[key] = value
              break
            case 'integer':
              parsedInput[key] = parseInt(value, 10)
              break
            case 'number':
              parsedInput[key] = parseFloat(value)
              break
            case 'boolean':
              parsedInput[key] = value.toLowerCase() === 'true' || value === '1'
              break
            case 'array':
              parsedInput[key] = value.startsWith('[') ? JSON.parse(value) : [value]
              break
            case 'object':
              parsedInput[key] = value.startsWith('{') ? JSON.parse(value) : { value }
              break
            default:
              if (value.startsWith('{') || value.startsWith('[')) {
                try {
                  parsedInput[key] = JSON.parse(value)
                } catch {
                  parsedInput[key] = value
                }
              } else if (!isNaN(Number(value)) && value.trim() !== '') {
                parsedInput[key] = Number(value)
              } else if (value.toLowerCase() === 'true') {
                parsedInput[key] = true
              } else if (value.toLowerCase() === 'false') {
                parsedInput[key] = false
              } else {
                parsedInput[key] = value
              }
          }
        } catch {
          parsedInput[key] = value
        }
      })

      // Run workflow
      const response = await workflowsAPI.runWithSchema({
        workflow: schema.workflow,
        input: parsedInput,
        stream: true,
        // Attribute the run to the saved workflow so it lists in its Runs
        // panel. Omit for a new/unsaved canvas (no workflow_id yet).
        ...(workflowId && workflowId !== 'new'
          ? { attribution_workflow_id: workflowId }
          : {}),
        ...(triggerNodeId ? { trigger_node_id: triggerNodeId } : {}),
      })

      track('workflow_run_started', { run_id: response.run_id })
      setRunId(response.run_id)

      // Get organization ID from localStorage
      const getOrgId = () => {
        try {
          const raw = localStorage.getItem('modulex_selected_organization')
          if (!raw) return null
          const parsed = JSON.parse(raw) as { id?: string }
          return parsed.id ?? null
        } catch {
          return null
        }
      }
      const orgId = getOrgId()

      // Close existing EventSource before creating new one
      if (eventSourceRef.current) {
        eventSourceRef.current.close()
        eventSourceRef.current = null
      }

      // Start listening to SSE
      const eventSource = new EventSource(
        `/api/workflows/listen/${response.run_id}?organization_id=${orgId}`
      )
      eventSourceRef.current = eventSource

      // Create node name to ID mapping
      const nodeNameToId = new Map<string, string>()
      const normalizeForMatch = (str: string): string => {
        return str.toLowerCase().replace(/[\s_-]+/g, '')
      }

      nodes.forEach(node => {
        const name = String(node.data.label || node.id)
        const nodeId = node.id
        nodeNameToId.set(nodeId.toLowerCase(), nodeId)
        nodeNameToId.set(name.toLowerCase(), nodeId)
        nodeNameToId.set(normalizeForMatch(nodeId), nodeId)
        nodeNameToId.set(normalizeForMatch(name), nodeId)
      })

      // Helper to get node ID from node name
      const getNodeId = (nodeName: string | undefined): string | undefined => {
        if (!nodeName) return undefined

        const lowerName = nodeName.toLowerCase()
        if (nodeNameToId.has(lowerName)) {
          return nodeNameToId.get(lowerName)
        }

        const normalized = normalizeForMatch(nodeName)
        if (nodeNameToId.has(normalized)) {
          return nodeNameToId.get(normalized)
        }

        const existingNode = nodes.find(
          n => n.id === nodeName || n.id.toLowerCase() === lowerName
        )
        if (existingNode) {
          return existingNode.id
        }

        return undefined
      }

      // SSE event handlers
      eventSource.onmessage = (event) => {
        try {
          const data = JSON.parse(event.data)

          // Backend keep-alive during inter-event gaps — no-op (don't buffer or
          // process it).
          if (data.type === 'heartbeat') return

          // Track SSE events in circular buffer
          const sseEvent = { type: data.type, data, timestamp: new Date() }
          if (sseEventsRef.current.length < MAX_SSE_EVENTS) {
            sseEventsRef.current.push(sseEvent)
          } else {
            sseEventsRef.current[sseEventsIndexRef.current] = sseEvent
            sseEventsIndexRef.current = (sseEventsIndexRef.current + 1) % MAX_SSE_EVENTS
          }

          // Handle event types
          if (data.type === 'node_update' && data.node) {
            const completedNodeId = getNodeId(data.node)
            if (completedNodeId) {
              if (data.output) {
                setNodeOutputs(prev => ({ ...prev, [completedNodeId]: data.output }))
              }
              setExecutionState(prev => ({ ...prev, [completedNodeId]: 'completed' }))
            }
          } else if (data.type === 'node_started' && data.node) {
            const nodeId = getNodeId(data.node)
            if (nodeId) {
              setExecutionState(prev => ({ ...prev, [nodeId]: 'running' }))
            }
          } else if (data.type === 'node_retry' && data.node) {
            const nodeId = getNodeId(data.node)
            if (nodeId) {
              setNodeOutputs(prev => ({
                ...prev,
                [nodeId]: {
                  _retry: true,
                  attempt: data.attempt,
                  max_attempts: data.max_attempts,
                  error: data.error_message || data.error || 'Unknown error',
                  error_type: data.error_type || 'Error',
                  next_retry_in: data.next_retry_in || 0,
                },
              }))
              setExecutionState(prev => ({ ...prev, [nodeId]: 'running' }))
            }
          } else if (data.type === 'node_end' && data.node) {
            const nodeId = getNodeId(data.node)
            if (nodeId) {
              if (data.output) {
                setNodeOutputs(prev => ({ ...prev, [nodeId]: data.output }))
              }
              setExecutionState(prev => ({ ...prev, [nodeId]: 'completed' }))
            }
          } else if (data.type === 'node_error' && data.node) {
            const rawErrorCode = data.code ?? data.error_code ?? data.data?.code
            const nodeErrorCode = typeof rawErrorCode === 'string' ? rawErrorCode : null
            const nodeId = getNodeId(data.node)
            if (nodeId) {
              nodeErrorCodesRef.current[nodeId] = nodeErrorCode
              setNodeOutputs(prev => ({
                ...prev,
                [nodeId]: {
                  _error: true,
                  error: data.error,
                  error_type: data.error_type,
                  code: nodeErrorCode,
                  attempts_made: data.attempts_made,
                  max_attempts: data.max_attempts,
                  recoverable: data.recoverable,
                },
              }))
              setExecutionState(prev => ({ ...prev, [nodeId]: 'error' }))
            }
          } else if (data.type === 'interrupt') {
            const interruptInfo = data.data || data
            let nodeId = getNodeId(interruptInfo.node || data.node)

            if (!nodeId) {
              const interruptTypeNodes = nodes.filter(
                n => n.data?.nodeType === 'interrupt' || n.type === 'interrupt'
              )
              if (interruptTypeNodes.length === 1) {
                nodeId = interruptTypeNodes[0].id
              } else if (interruptTypeNodes.length > 1) {
                setExecutionState(prev => {
                  const completedNodes = Object.entries(prev)
                    .filter(([, state]) => state === 'completed')
                    .map(([id]) => id)

                  for (const edge of edges) {
                    if (completedNodes.includes(edge.source) && edge.target) {
                      const targetNode = interruptTypeNodes.find(n => n.id === edge.target)
                      if (targetNode) {
                        nodeId = targetNode.id
                        break
                      }
                    }
                  }

                  if (!nodeId && interruptTypeNodes.length > 0) {
                    nodeId = interruptTypeNodes[0].id
                  }

                  return prev
                })
              }
            }

            if (nodeId) {
              setExecutionState(prev => ({ ...prev, [nodeId as string]: 'running' }))
            }

            if (interruptInfo.thread_id) {
              setThreadId(interruptInfo.thread_id)
            }

            setInterruptData({
              nodeId: nodeId || '',
              threadId: interruptInfo.thread_id || '',
              message: interruptInfo.message || 'Workflow is waiting for input',
              resumeSchema: interruptInfo.resume_schema,
              examples: interruptInfo.examples,
              data: interruptInfo.data,
            })

            toast.info('Workflow is waiting for your input')
          } else if (data.type === 'done' || data.type === 'end') {
            setExecutionState(prev => {
              const newState = { ...prev }
              Object.keys(newState).forEach(nodeId => {
                if (newState[nodeId] === 'running') {
                  newState[nodeId] = 'completed'
                }
              })
              return newState
            })
            setIsRunning(false)
            eventSource.close()
            toast.success('Workflow completed')
          } else if (data.type === 'error') {
            setIsRunning(false)
            setExecutionState({})
            eventSource.close()
            const errorMessage = data.message || data.data?.message || 'Workflow execution failed'
            const failedNode = data.node || data.data?.node
            setErrorDialogData({
              show: true,
              error: errorMessage,
              // Only the node the terminal frame names — a code from an earlier,
              // recovered node_error must not be attributed to this failure.
              errorCode: nodeErrorCodesRef.current[getNodeId(failedNode) ?? ''] ?? null,
              errorNode: failedNode,
              runId: response.run_id,
              sseEvents: getSseEventsInOrder(),
            })
          }
        } catch (e) {
          console.error('[Workflow SSE] Parse error:', e)
        }
      }

      eventSource.onerror = () => {
        setIsRunning(false)
        setExecutionState({})
        eventSource.close()
        setErrorDialogData({
          show: true,
          error: 'Connection to workflow execution lost',
          runId: response.run_id,
          sseEvents: getSseEventsInOrder(),
        })
      }
    } catch (error: any) {
      // Run-admission denial (403/429): the gate ran BEFORE any run row, so
      // there is no run_id, no stream, no task. Roll back the optimistic running
      // state and route to the CTA — do NOT open the generic error dialog.
      if (isWorkspaceLimitError(error)) {
        setIsRunning(false)
        setExecutionState({})
        setNodeOutputs({})
        handleWorkspaceLimit(error)
        return
      }
      console.error('Failed to run workflow:', error)
      setIsRunning(false)
      setExecutionState({})
      setErrorDialogData({
        show: true,
        error: error.message || 'Failed to run workflow',
        diagnostics: diagnosticsFromPayload(error),
        sseEvents: getSseEventsInOrder(),
      })
    }
  }, [getDBSchemaRef, runInput, getSseEventsInOrder, workflowId])

  // Handle stop workflow
  const handleStopWorkflow = useCallback(async () => {
    if (!runId) return

    try {
      await workflowsAPI.stopRun(runId)
      track('workflow_run_stopped', { run_id: runId })
      setIsRunning(false)
      setExecutionState({})
      if (eventSourceRef.current) {
        eventSourceRef.current.close()
        eventSourceRef.current = null
      }
      toast.info('Workflow stopped')
    } catch (error: any) {
      console.error('Failed to stop workflow:', error)
      toast.error(error.message || 'Failed to stop workflow')
    }
  }, [runId])

  // Handle interrupt submission (resume workflow)
  const handleInterruptSubmit = useCallback(
    async (formValues: Record<string, any>) => {
      if (!interruptData || !threadId) {
        toast.error('No interrupt data or thread ID available')
        return
      }

      const schema = interruptData.resumeSchema
      if (schema?.required && Array.isArray(schema.required)) {
        const missingFields = schema.required.filter((field: string) => {
          const value = formValues[field]
          if (typeof value === 'boolean') return false
          if (typeof value === 'number') return false
          return value === undefined || value === null || value === ''
        })
        if (missingFields.length > 0) {
          toast.error(`Please fill in required fields: ${missingFields.join(', ')}`)
          return
        }
      }

      setIsResuming(true)
      try {
        const dbSchema = getDBSchemaRef.current?.()
        if (!dbSchema) {
          toast.error('Workflow schema not available')
          return
        }

        const response = await workflowsAPI.resumeWorkflow(
          threadId,
          formValues,
          dbSchema.workflow,
          runId || undefined
        )

        setInterruptData(null)
        setInterruptFormValues({})
        setShowOptionalFields(false)

        if (response.run_id && response.run_id !== runId) {
          setRunId(response.run_id)
        }

        toast.success('Workflow resumed')
      } catch (error: any) {
        // A resume re-enters execution and can hit a limit denial. Route only
        // UNAMBIGUOUS limit denials (429, or a 403 carrying a real limit
        // code) to the CTA — a bare 403 may be the resume guard's user-mismatch,
        // not a quota (open question: whether resume re-fires the admission gate).
        if (isWorkspaceLimitError(error) && (error.status !== 403 || !!error.code)) {
          handleWorkspaceLimit(error)
          return
        }
        console.error('Failed to resume workflow:', error)
        toast.error(error.message || 'Failed to resume workflow')
      } finally {
        setIsResuming(false)
      }
    },
    [interruptData, threadId, runId, getDBSchemaRef]
  )

  return {
    // Running state
    isRunning,
    runId,
    executionState,
    nodeOutputs,
    threadId,

    // Interrupt state
    interruptData,
    isResuming,
    interruptFormValues,
    setInterruptFormValues,
    showOptionalFields,
    setShowOptionalFields,

    // Run dialog state
    showRunDialog,
    setShowRunDialog,
    runInput,
    setRunInput,

    // Error dialog state
    errorDialogData,
    setErrorDialogData,

    // Actions
    handleRunWorkflow,
    handleStopWorkflow,
    handleInterruptSubmit,
    resetExecutionState,

    // Ref for external cleanup
    eventSourceRef,
  }
}
