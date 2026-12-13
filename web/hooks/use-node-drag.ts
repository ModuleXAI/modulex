import { useCallback, useRef, type Dispatch, type MutableRefObject, type SetStateAction } from 'react'
import type { Node as FlowNode, Edge as FlowEdge, ReactFlowInstance } from '@xyflow/react'
import type { useOptionalWorkflowSocketContext } from '@/contexts/workflow-socket-context'
import {
  absoluteNodePosition,
  isContainerNode,
  reparentNode,
  sortContainersFirst,
} from '@/lib/workflow/container-nodes'

type WsContext = ReturnType<typeof useOptionalWorkflowSocketContext>

interface HistorySnapshot {
  nodes: FlowNode[]
  edges: FlowEdge[]
}

interface UseNodeDragOptions {
  isDraggingRef: MutableRefObject<boolean>
  historyRef: MutableRefObject<HistorySnapshot[]>
  nodesRef: MutableRefObject<FlowNode[]>
  edgesRef: MutableRefObject<FlowEdge[]>
  wsContext: WsContext
  setNodes: Dispatch<SetStateAction<FlowNode[]>>
  reactFlowInstance: ReactFlowInstance
}

export function useNodeDrag({
  isDraggingRef,
  historyRef,
  nodesRef,
  edgesRef,
  wsContext,
  setNodes,
  reactFlowInstance,
}: UseNodeDragOptions) {
  const dragStartRef = useRef<{
    pointer: { x: number; y: number };
    absolutePositions: Map<string, { x: number; y: number }>;
  } | null>(null)

  const eventPoint = (event: React.MouseEvent | MouseEvent | TouchEvent) => {
    const touchEvent = event as TouchEvent
    if (touchEvent.touches?.length > 0) {
      return { x: touchEvent.touches[0].clientX, y: touchEvent.touches[0].clientY }
    }
    const mouseEvent = event as MouseEvent
    return { x: mouseEvent.clientX, y: mouseEvent.clientY }
  }

  // Drag handlers - skip expensive calculations during drag for better performance
  const handleNodeDragStart = useCallback((
    event: React.MouseEvent | MouseEvent | TouchEvent,
    _node: FlowNode,
    draggedNodes: FlowNode[] = [_node],
  ) => {
    isDraggingRef.current = true;
    // Save to history before drag for undo support
    historyRef.current = [...historyRef.current, {
      nodes: nodesRef.current.map(n => ({ ...n, data: { ...n.data } })),
      edges: edgesRef.current.map(e => ({ ...e })),
    }].slice(-20);
    dragStartRef.current = {
      pointer: eventPoint(event),
      absolutePositions: new Map(
        draggedNodes.map((node) => [node.id, absoluteNodePosition(node, nodesRef.current)]),
      ),
    }
  }, [edgesRef, historyRef, isDraggingRef, nodesRef]);

  // React Flow passes a native event here; @xyflow ≤12.10 typed it as React.MouseEvent,
  // ≥12.11 as MouseEvent | TouchEvent — accept both so the build is range-agnostic.
  const handleNodeDragStop = useCallback((event: React.MouseEvent | MouseEvent | TouchEvent, _node: FlowNode, draggedNodes: FlowNode[] = [_node]) => {
    isDraggingRef.current = false;
    const start = dragStartRef.current
    dragStartRef.current = null
    const pointer = eventPoint(event)
    const zoom = reactFlowInstance.getViewport().zoom || 1
    const delta = start
      ? { x: (pointer.x - start.pointer.x) / zoom, y: (pointer.y - start.pointer.y) / zoom }
      : { x: 0, y: 0 }
    const currentNodes = nodesRef.current
    const updates = new Map<string, FlowNode>()

    for (const draggedNode of draggedNodes) {
      if (draggedNode.id === '__start__' || isContainerNode(draggedNode)) {
        updates.set(draggedNode.id, draggedNode)
        continue
      }
      const startAbsolute = start?.absolutePositions.get(draggedNode.id)
      const absolute = startAbsolute
        ? { x: startAbsolute.x + delta.x, y: startAbsolute.y + delta.y }
        : absoluteNodePosition(draggedNode, currentNodes)
      const center = {
        x: absolute.x + (draggedNode.measured?.width || draggedNode.width || 0) / 2,
        y: absolute.y + (draggedNode.measured?.height || draggedNode.height || 0) / 2,
      }
      const parent = currentNodes.find((candidate) => {
        if (candidate.id === draggedNode.id || !isContainerNode(candidate)) return false
        const origin = absoluteNodePosition(candidate, currentNodes)
        const width = candidate.measured?.width || candidate.width || Number(candidate.style?.width) || 0
        const height = candidate.measured?.height || candidate.height || Number(candidate.style?.height) || 0
        return center.x >= origin.x && center.x <= origin.x + width && center.y >= origin.y && center.y <= origin.y + height
      }) || null
      updates.set(draggedNode.id, reparentNode(draggedNode, parent, currentNodes, absolute))
    }

    setNodes((nodes) => sortContainersFirst(nodes.map((node) => updates.get(node.id) || node)))

    // Emit WebSocket events for moved nodes (if connected)
    if (wsContext && draggedNodes.length > 0) {
      const membershipChanges = Array.from(updates.values()).filter((node) => {
        const before = currentNodes.find((candidate) => candidate.id === node.id)
        return before?.parentId !== node.parentId
      })
      if (membershipChanges.length > 0) {
        const version = wsContext.version
        wsContext.emitBatch(Array.from(updates.values()).map((node) => ({
          type: 'node:update' as const,
          version,
          payload: {
            nodeId: node.id,
            updates: {
              x: Math.round(node.position.x),
              y: Math.round(node.position.y),
              parent_id: node.parentId || null,
            },
          },
        })))
      } else if (draggedNodes.length === 1) {
        // Single node move — __start__ included; WS persists it as start_position.
        const movedNode = updates.get(draggedNodes[0].id) || draggedNodes[0];
        wsContext.emitNodeMove(movedNode.id, {
          x: Math.round(movedNode.position.x),
          y: Math.round(movedNode.position.y),
        });
      } else {
        // Multi-node move — __start__ included.
        const moves = draggedNodes.map((node) => updates.get(node.id) || node).map(n => ({
          nodeId: n.id,
          position: {
            x: Math.round(n.position.x),
            y: Math.round(n.position.y),
          },
        }));
        if (moves.length > 0) {
          wsContext.emitNodesMove(moves);
        }
      }
    }
  }, [isDraggingRef, nodesRef, reactFlowInstance, setNodes, wsContext]);

  const handleSelectionDragStart = useCallback((
    event: React.MouseEvent | MouseEvent | TouchEvent,
    draggedNodes: FlowNode[],
  ) => {
    if (draggedNodes[0]) handleNodeDragStart(event, draggedNodes[0], draggedNodes)
  }, [handleNodeDragStart])

  const handleSelectionDragStop = useCallback((
    event: React.MouseEvent | MouseEvent | TouchEvent,
    draggedNodes: FlowNode[],
  ) => {
    if (draggedNodes[0]) handleNodeDragStop(event, draggedNodes[0], draggedNodes)
  }, [handleNodeDragStop])

  return {
    handleNodeDragStart,
    handleNodeDragStop,
    handleSelectionDragStart,
    handleSelectionDragStop,
  };
}
