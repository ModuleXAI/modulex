'use client'

import React, {
  createContext,
  useContext,
  useCallback,
  useRef,
  useEffect,
  type ReactNode,
} from 'react'
import { useWorkflowSocket } from '@/hooks/use-workflow-socket'
import type {
  JoinedEvent,
  BroadcastEvent,
  ConflictEvent,
  ErrorEvent,
  UserPresence,
  NodeAddEvent,
  NodeUpdateEvent,
  NodesMoveEvent,
  InputParamsUpdateEvent,
  WorkflowMetadataUpdateEvent,
  BatchOperationEvent,
  WorkflowDeletedEvent,
  CursorMovePayload,
} from '@/lib/websocket/types'
import { useWorkflowSyncStore, type RemoteCursor } from '@/stores/workflow-sync-store'
import { toast } from 'sonner'

/**
 * WorkflowSocketContext provides WebSocket functionality to the workflow canvas
 * and its child components for real-time collaboration.
 */

interface WorkflowSocketContextValue {
  // Connection state
  isConnected: boolean
  isConnecting: boolean
  connectionError: Error | null

  // Workflow state
  version: number
  isSaving: boolean
  lastSyncedAt: string | null

  // Presence
  users: UserPresence[]
  nodeLocks: Record<string, string>
  currentUserId: string | null

  // Connection actions
  connect: () => Promise<void>
  disconnect: () => void

  // Node operations
  emitNodeAdd: (node: NodeAddEvent['payload']['node']) => string | null
  emitNodeDelete: (nodeId: string) => string | null
  emitNodesDelete: (nodeIds: string[]) => string | null
  emitNodeUpdate: (nodeId: string, updates: NodeUpdateEvent['payload']['updates']) => string | null
  emitNodeMove: (nodeId: string, position: { x: number; y: number }) => string | null
  emitNodesMove: (moves: NodesMoveEvent['payload']['moves']) => string | null
  emitNodeDuplicate: (sourceNodeId: string, newNode: { id: string; name?: string; x: number; y: number }) => string | null
  emitNodeToggleEnabled: (nodeId: string, enabled: boolean) => string | null

  // Edge operations
  emitEdgeConnect: (source: string, target?: string, sourceHandle?: string, condition?: import('@/lib/websocket/types').EdgeCondition) => string | null
  emitEdgeDisconnect: (source: string, target?: string, sourceHandle?: string, condition?: import('@/lib/websocket/types').EdgeCondition) => string | null

  // Workflow operations
  emitInputParamsUpdate: (inputParameters: InputParamsUpdateEvent['payload']['inputParameters']) => string | null
  emitMetadataUpdate: (metadata: WorkflowMetadataUpdateEvent['payload']) => string | null
  emitBatch: (operations: BatchOperationEvent['payload']['operations']) => string | null

  // Cursor
  emitCursor: (nodeId: string | null) => void
  emitCursorMove: (payload: CursorMovePayload) => void
  remoteCursors: Map<string, RemoteCursor>

  // Locking
  requestLock: (nodeId: string) => Promise<boolean>
  releaseLock: (nodeId: string) => void
  isNodeLockedByOther: (nodeId: string) => boolean
  getNodeLockOwner: (nodeId: string) => UserPresence | null
  isMyLock: (nodeId: string) => boolean

  // Idle state
  isIdle: boolean
}

const WorkflowSocketContext = createContext<WorkflowSocketContextValue | null>(null)

interface WorkflowSocketProviderProps {
  workflowId: string | null
  organizationId: string | null
  children: ReactNode

  /** Called when workflow data is received from server */
  onWorkflowLoaded?: (data: JoinedEvent) => void

  /** Called when receiving changes from other users */
  onExternalUpdate?: (event: BroadcastEvent) => void

  /** Called when conflict occurs - default shows toast and triggers reload */
  onConflict?: (event: ConflictEvent) => void

  /** Called when workflow is deleted by another user */
  onWorkflowDeleted?: (event: WorkflowDeletedEvent) => void

  /** Current user ID for presence */
  currentUserId?: string | null
}

export function WorkflowSocketProvider({
  workflowId,
  organizationId,
  children,
  onWorkflowLoaded,
  onExternalUpdate,
  onConflict,
  onWorkflowDeleted,
  currentUserId = null,
}: WorkflowSocketProviderProps) {
  const callbacksRef = useRef({ onWorkflowLoaded, onExternalUpdate, onConflict, onWorkflowDeleted })

  // Set currentUserId in store for cursor filtering
  useEffect(() => {
    useWorkflowSyncStore.getState().setCurrentUserId(currentUserId)
  }, [currentUserId])

  // Update ref when callbacks change
  React.useEffect(() => {
    callbacksRef.current = { onWorkflowLoaded, onExternalUpdate, onConflict, onWorkflowDeleted }
  }, [onWorkflowLoaded, onExternalUpdate, onConflict, onWorkflowDeleted])

  // Default conflict handler
  const handleConflict = useCallback((event: ConflictEvent) => {
    console.warn('[WorkflowSocketProvider] Conflict detected:', event)

    if (callbacksRef.current.onConflict) {
      callbacksRef.current.onConflict(event)
    } else {
      // Default behavior: show toast and trigger reload
      toast.warning('Your changes conflicted with another user. Reloading workflow...')
    }
  }, [])

  // Default error handler
  const handleError = useCallback((event: ErrorEvent) => {
    console.error('[WorkflowSocketProvider] Error:', event)

    switch (event.code) {
      case 'workflow_not_found':
        toast.error('Workflow not found')
        break
      case 'access_denied':
        toast.error('You do not have permission to edit this workflow')
        break
      case 'rate_limited':
        toast.warning('Too many requests. Please slow down.')
        break
      default:
        toast.error(event.message || 'An error occurred')
    }
  }, [])

  // Default workflow deleted handler
  const handleWorkflowDeleted = useCallback((event: WorkflowDeletedEvent) => {
    console.warn('[WorkflowSocketProvider] Workflow deleted:', event)

    if (callbacksRef.current.onWorkflowDeleted) {
      callbacksRef.current.onWorkflowDeleted(event)
    } else {
      // Default behavior: show toast
      toast.error(`This workflow has been deleted by ${event.deletedBy.userName}`)
    }
  }, [])

  // Use the WebSocket hook
  const {
    isConnected,
    isConnecting,
    connectionError,
    version,
    isSaving,
    lastSyncedAt,
    users,
    nodeLocks,
    connect,
    disconnect,
    emitNodeAdd,
    emitNodeDelete,
    emitNodesDelete,
    emitNodeUpdate,
    emitNodeMove,
    emitNodesMove,
    emitNodeDuplicate,
    emitNodeToggleEnabled,
    emitEdgeConnect,
    emitEdgeDisconnect,
    emitInputParamsUpdate,
    emitMetadataUpdate,
    emitBatch,
    emitCursor,
    emitCursorMove,
    remoteCursors,
    requestLock,
    releaseLock,
    isNodeLockedByOther,
    getNodeLockOwner,
    isMyLock,
    isIdle,
  } = useWorkflowSocket(workflowId, organizationId, {
    onWorkflowLoaded: (data) => callbacksRef.current.onWorkflowLoaded?.(data),
    onExternalUpdate: (event) => callbacksRef.current.onExternalUpdate?.(event),
    onConflict: handleConflict,
    onError: handleError,
    onWorkflowDeleted: handleWorkflowDeleted,
  })

  const contextValue: WorkflowSocketContextValue = {
    // Connection state
    isConnected,
    isConnecting,
    connectionError,

    // Workflow state
    version,
    isSaving,
    lastSyncedAt,

    // Presence
    users,
    nodeLocks,
    currentUserId,

    // Connection actions
    connect,
    disconnect,

    // Node operations
    emitNodeAdd,
    emitNodeDelete,
    emitNodesDelete,
    emitNodeUpdate,
    emitNodeMove,
    emitNodesMove,
    emitNodeDuplicate,
    emitNodeToggleEnabled,

    // Edge operations
    emitEdgeConnect,
    emitEdgeDisconnect,

    // Workflow operations
    emitInputParamsUpdate,
    emitMetadataUpdate,
    emitBatch,

    // Cursor
    emitCursor,
    emitCursorMove,
    remoteCursors,

    // Locking
    requestLock,
    releaseLock,
    isNodeLockedByOther,
    getNodeLockOwner,
    isMyLock,

    // Idle state
    isIdle,
  }

  return (
    <WorkflowSocketContext.Provider value={contextValue}>
      {children}
    </WorkflowSocketContext.Provider>
  )
}

/**
 * Hook to access the WorkflowSocketContext
 *
 * @throws Error if used outside of WorkflowSocketProvider
 */
export function useWorkflowSocketContext(): WorkflowSocketContextValue {
  const context = useContext(WorkflowSocketContext)

  if (!context) {
    throw new Error(
      'useWorkflowSocketContext must be used within a WorkflowSocketProvider'
    )
  }

  return context
}

/**
 * Optional hook that returns null if outside provider
 * (useful for components that might be used both inside and outside the provider)
 */
export function useOptionalWorkflowSocketContext(): WorkflowSocketContextValue | null {
  return useContext(WorkflowSocketContext)
}
