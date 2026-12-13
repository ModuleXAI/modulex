import { useCallback, useRef, MutableRefObject } from 'react'
import type { Node as FlowNode, Edge as FlowEdge } from '@xyflow/react'

interface HistorySnapshot {
  nodes: FlowNode[]
  edges: FlowEdge[]
}

interface WebSocketContext {
  version: number
  emitBatch: (operations: any[]) => void
}

interface UseWorkflowHistoryOptions {
  /** Ref to current nodes */
  nodesRef: MutableRefObject<FlowNode[]>
  /** Ref to current edges */
  edgesRef: MutableRefObject<FlowEdge[]>
  /** Function to update nodes state */
  setNodes: (nodes: FlowNode[] | ((prev: FlowNode[]) => FlowNode[])) => void
  /** Function to update edges state */
  setEdges: (edges: FlowEdge[] | ((prev: FlowEdge[]) => FlowEdge[])) => void
  /** WebSocket context for sync (optional) */
  wsContext?: WebSocketContext | null
  /** Maximum history size (default: 50) */
  maxHistorySize?: number
  /** External history ref (optional - if provided, hook uses this instead of creating its own) */
  historyRef?: MutableRefObject<HistorySnapshot[]>
}

interface UseWorkflowHistoryReturn {
  /** Save current state to history (call before making changes) */
  saveToHistory: () => void
  /** Undo last action */
  handleUndo: () => void
  /** Redo last undone action */
  handleRedo: () => void
  /** Check if undo is available */
  canUndo: () => boolean
  /** Check if redo is available */
  canRedo: () => boolean
}

/**
 * Hook to manage undo/redo history for workflow canvas.
 * Handles state snapshots and WebSocket synchronization.
 *
 * @example
 * ```tsx
 * const { saveToHistory, handleUndo, handleRedo } = useWorkflowHistory({
 *   nodesRef,
 *   edgesRef,
 *   setNodes,
 *   setEdges,
 *   wsContext,
 * })
 *
 * // Before making a change
 * saveToHistory()
 * setNodes(newNodes)
 * ```
 */
export function useWorkflowHistory({
  nodesRef,
  edgesRef,
  setNodes,
  setEdges,
  wsContext,
  maxHistorySize = 50,
  historyRef: externalHistoryRef,
}: UseWorkflowHistoryOptions): UseWorkflowHistoryReturn {
  // History stacks stored in refs to avoid re-renders
  // Use external historyRef if provided (allows inline saves in event handlers)
  const internalHistoryRef = useRef<HistorySnapshot[]>([])
  const historyRef = externalHistoryRef ?? internalHistoryRef
  const futureRef = useRef<HistorySnapshot[]>([])

  // Helper to create a shallow snapshot of current state
  const createSnapshot = useCallback((): HistorySnapshot => ({
    nodes: nodesRef.current.map(n => ({ ...n, data: { ...n.data } })),
    edges: edgesRef.current.map(e => ({ ...e })),
  }), [nodesRef, edgesRef])

  // Helper to compute diff operations for WebSocket sync
  const computeDiffOperations = useCallback((
    currentNodes: FlowNode[],
    currentEdges: FlowEdge[],
    targetState: HistorySnapshot,
    version: number
  ): any[] => {
    const operations: any[] = []
    const currentNodeIds = new Set(currentNodes.map(n => n.id))
    const targetNodeIds = new Set(targetState.nodes.map(n => n.id))
    const currentEdgeKeys = new Set(currentEdges.map(e => `${e.source}-${e.target}-${e.sourceHandle || ''}`))
    const targetEdgeKeys = new Set(targetState.edges.map(e => `${e.source}-${e.target}-${e.sourceHandle || ''}`))

    // Nodes to add (in target but not in current)
    targetState.nodes.forEach((node) => {
      if (!currentNodeIds.has(node.id) && node.id !== '__start__') {
        operations.push({
          type: 'node:add' as const,
          version,
          payload: {
            node: {
              id: node.id,
              type: node.type,
              name: node.data.label || node.data.name || node.type,
              description: node.data.description || '',
              enabled: node.data.enabled ?? true,
              x: node.position.x,
              y: node.position.y,
              config: node.data.config || {},
            },
          },
        })
      }
    })

    // Nodes to delete (in current but not in target)
    currentNodes.forEach((node) => {
      if (!targetNodeIds.has(node.id) && node.id !== '__start__') {
        operations.push({
          type: 'node:delete' as const,
          version,
          payload: { nodeId: node.id },
        })
      }
    })

    // Edges to connect (in target but not in current)
    targetState.edges.forEach((edge) => {
      const key = `${edge.source}-${edge.target}-${edge.sourceHandle || ''}`
      if (!currentEdgeKeys.has(key)) {
        operations.push({
          type: 'edge:connect' as const,
          version,
          payload: {
            source: edge.source,
            target: edge.target,
            sourceHandle: edge.sourceHandle || undefined,
          },
        })
      }
    })

    // Edges to disconnect (in current but not in target)
    currentEdges.forEach((edge) => {
      const key = `${edge.source}-${edge.target}-${edge.sourceHandle || ''}`
      if (!targetEdgeKeys.has(key)) {
        operations.push({
          type: 'edge:disconnect' as const,
          version,
          payload: {
            source: edge.source,
            target: edge.target,
            sourceHandle: edge.sourceHandle || undefined,
          },
        })
      }
    })

    // Node position changes
    targetState.nodes.forEach((targetNode) => {
      const currentNode = currentNodes.find(n => n.id === targetNode.id)
      if (currentNode && (currentNode.position.x !== targetNode.position.x || currentNode.position.y !== targetNode.position.y)) {
        operations.push({
          type: 'node:move' as const,
          version,
          payload: {
            nodeId: targetNode.id,
            position: { x: targetNode.position.x, y: targetNode.position.y },
          },
        })
      }
    })

    return operations
  }, [])

  // Save current state to history for undo
  const saveToHistory = useCallback(() => {
    const snapshot = createSnapshot()
    historyRef.current = [...historyRef.current, snapshot].slice(-maxHistorySize)
    // Clear future stack when new action is performed (standard undo/redo behavior)
    futureRef.current = []
  }, [createSnapshot, maxHistorySize])

  // Undo last action
  const handleUndo = useCallback(() => {
    if (historyRef.current.length === 0) {
      return
    }

    const lastState = historyRef.current[historyRef.current.length - 1]
    const currentNodes = nodesRef.current
    const currentEdges = edgesRef.current

    // Save current state to future stack for redo
    const currentSnapshot = createSnapshot()
    futureRef.current = [...futureRef.current, currentSnapshot].slice(-maxHistorySize)

    // Remove from history and apply
    historyRef.current = historyRef.current.slice(0, -1)
    setNodes(lastState.nodes)
    setEdges(lastState.edges)

    // Emit undo changes via WebSocket
    if (wsContext) {
      const operations = computeDiffOperations(currentNodes, currentEdges, lastState, wsContext.version)
      if (operations.length > 0) {
        wsContext.emitBatch(operations)
      }
    }
  }, [nodesRef, edgesRef, setNodes, setEdges, wsContext, createSnapshot, computeDiffOperations, maxHistorySize])

  // Redo last undone action
  const handleRedo = useCallback(() => {
    if (futureRef.current.length === 0) {
      return
    }

    const nextState = futureRef.current[futureRef.current.length - 1]
    const currentNodes = nodesRef.current
    const currentEdges = edgesRef.current

    // Save current state to history stack
    const currentSnapshot = createSnapshot()
    historyRef.current = [...historyRef.current, currentSnapshot].slice(-maxHistorySize)

    // Remove from future and apply
    futureRef.current = futureRef.current.slice(0, -1)
    setNodes(nextState.nodes)
    setEdges(nextState.edges)

    // Emit redo changes via WebSocket
    if (wsContext) {
      const operations = computeDiffOperations(currentNodes, currentEdges, nextState, wsContext.version)
      if (operations.length > 0) {
        wsContext.emitBatch(operations)
      }
    }
  }, [nodesRef, edgesRef, setNodes, setEdges, wsContext, createSnapshot, computeDiffOperations, maxHistorySize])

  // Check if undo/redo is available
  const canUndo = useCallback(() => historyRef.current.length > 0, [])
  const canRedo = useCallback(() => futureRef.current.length > 0, [])

  return {
    saveToHistory,
    handleUndo,
    handleRedo,
    canUndo,
    canRedo,
  }
}
