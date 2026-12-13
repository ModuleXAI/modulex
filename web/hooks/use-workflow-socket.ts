'use client'

import { useEffect, useRef, useCallback } from 'react'
import { Socket } from 'socket.io-client'
import { nanoid } from 'nanoid'
import {
  socketClient,
  EMIT_EVENTS,
  LISTEN_EVENTS,
  SOCKET_CONFIG,
  type JoinedEvent,
  type AckEvent,
  type ConflictEvent,
  type ErrorEvent,
  type PresenceEvent,
  type LockAckEvent,
  type LockDeniedEvent,
  type LockAcquiredEvent,
  type LockReleasedEvent,
  type UnlockAckEvent,
  type LocksReleasedEvent,
  type SavedEvent,
  type WorkflowDeletedEvent,
  type BroadcastEvent,
  type NodeAddEvent,
  type NodeDeleteEvent,
  type NodesDeleteEvent,
  type NodeUpdateEvent,
  type NodeMoveEvent,
  type NodesMoveEvent,
  type NodeDuplicateEvent,
  type NodeToggleEnabledEvent,
  type EdgeConnectEvent,
  type EdgeDisconnectEvent,
  type InputParamsUpdateEvent,
  type WorkflowMetadataUpdateEvent,
  type BatchOperationEvent,
  type CursorMovePayload,
  type CursorMovedEvent,
  type UserIdleChangedEvent,
  type WorkflowExternalUpdatedEvent,
  type WorkflowsListEvent,
} from '@/lib/websocket'
import { useIdleDetection } from './use-idle-detection'
import { useWorkflowSyncStore } from '@/stores/workflow-sync-store'
import { consumePendingLayoutEcho } from '@/lib/workflow/layout-echo'

interface UseWorkflowSocketOptions {
  /** Callback when workflow data is received from 'joined' event */
  onWorkflowLoaded?: (data: JoinedEvent) => void
  /** Callback when receiving changes from other users */
  onExternalUpdate?: (event: BroadcastEvent) => void
  /** Callback when conflict occurs */
  onConflict?: (event: ConflictEvent) => void
  /** Callback on error */
  onError?: (event: ErrorEvent) => void
  /** Callback when workflow is deleted by another user */
  onWorkflowDeleted?: (event: WorkflowDeletedEvent) => void
  /** Callback when workflow is updated externally (e.g., from Composer) */
  onComposerUpdate?: (event: WorkflowExternalUpdatedEvent) => void
}

// Module-level refs to persist across component instances during navigation
// This is needed because when navigating between workflows, old and new components
// are different React instances and can't share component-level refs
let globalCleanupTimeout: ReturnType<typeof setTimeout> | null = null
let globalJoinedWorkflowId: string | null = null
let globalIsIdleDisconnected = false
let globalJoinRetryTimeout: ReturnType<typeof setTimeout> | null = null
let globalJoinRetryCount = 0

export function useWorkflowSocket(
  workflowId: string | null,
  organizationId: string | null,
  options: UseWorkflowSocketOptions = {}
) {
  const { onWorkflowLoaded, onExternalUpdate, onConflict, onError, onWorkflowDeleted, onComposerUpdate } = options

  const socketRef = useRef<Socket | null>(null)
  const callbacksRef = useRef({ onWorkflowLoaded, onExternalUpdate, onConflict, onError, onWorkflowDeleted, onComposerUpdate })
  const isConnectingRef = useRef(false) // Ref for immediate connection state tracking

  // Update callbacks ref when they change
  useEffect(() => {
    callbacksRef.current = { onWorkflowLoaded, onExternalUpdate, onConflict, onError, onWorkflowDeleted, onComposerUpdate }
  }, [onWorkflowLoaded, onExternalUpdate, onConflict, onError, onWorkflowDeleted, onComposerUpdate])

  // Use selective subscriptions to avoid infinite re-renders
  // Only subscribe to values we need for the return object
  const isConnected = useWorkflowSyncStore(state => state.isConnected)
  const isConnecting = useWorkflowSyncStore(state => state.isConnecting)
  const connectionError = useWorkflowSyncStore(state => state.connectionError)
  const version = useWorkflowSyncStore(state => state.version)
  const isSaving = useWorkflowSyncStore(state => state.isSaving)
  const lastSyncedAt = useWorkflowSyncStore(state => state.lastSyncedAt)
  const users = useWorkflowSyncStore(state => state.users)
  const nodeLocks = useWorkflowSyncStore(state => state.nodeLocks)
  const isNodeLockedByOther = useWorkflowSyncStore(state => state.isNodeLockedByOther)
  const getNodeLockOwner = useWorkflowSyncStore(state => state.getNodeLockOwner)
  const isMyLock = useWorkflowSyncStore(state => state.isMyLock)
  const remoteCursors = useWorkflowSyncStore(state => state.remoteCursors)

  // Store version ref for emit functions (avoids dependency on version which changes frequently)
  const versionRef = useRef(version)
  useEffect(() => {
    versionRef.current = version
  }, [version])

  /**
   * Setup all event listeners on the socket
   * Uses getState() to avoid dependency on reactive store values
   */
  const setupEventListeners = useCallback((socket: Socket) => {
    // --- Connection Events ---

    // Joined workflow
    socket.on(LISTEN_EVENTS.JOINED, (data: JoinedEvent) => {
      // Clear join retry timeout - we got the response
      if (globalJoinRetryTimeout) {
        clearTimeout(globalJoinRetryTimeout)
        globalJoinRetryTimeout = null
      }
      globalJoinRetryCount = 0
      const s = useWorkflowSyncStore.getState()
      s.setVersion(data.version)
      s.updateUsers(data.users)
      s.setNodeLocks(data.nodeLocks)

      // Merge input parameters from top-level 'input' field into workflow.inputParameters
      // Backend sends input params separately, but canvas expects them in workflow.inputParameters
      const workflowWithInput = {
        ...data.workflow,
        inputParameters: data.input ?? data.workflow.inputParameters ?? {},
      }

      // Store the workflow data for the canvas to use
      // liveDeploymentId is always sent by backend (null if no deployment)
      s.setLoadedWorkflow(workflowWithInput, data.version, data.liveDeploymentId)
      callbacksRef.current.onWorkflowLoaded?.(data)
    })

    // Left workflow
    socket.on(LISTEN_EVENTS.LEFT, () => {
      const s = useWorkflowSyncStore.getState()
      s.setVersion(0)
      s.updateUsers([])
      s.setNodeLocks({})
      s.clearMyLocks()
    })

    // --- Acknowledgments ---

    // Operation acknowledged
    socket.on(LISTEN_EVENTS.ACK, (data: AckEvent) => {
      const s = useWorkflowSyncStore.getState()
      s.setVersion(data.version)
      s.setSaving(false)
    })

    // Conflict detected
    socket.on(LISTEN_EVENTS.CONFLICT, (data: ConflictEvent) => {
      console.warn('[useWorkflowSocket] Conflict detected:', data)
      useWorkflowSyncStore.getState().clearPendingOperations()
      callbacksRef.current.onConflict?.(data)
    })

    // Error
    socket.on(LISTEN_EVENTS.ERROR, (data: ErrorEvent) => {
      console.error('[useWorkflowSocket] Error:', data)
      // Handle workflow not found error
      if (data.code === 'workflow_not_found') {
        useWorkflowSyncStore.getState().setNotFound(true)
      }
      callbacksRef.current.onError?.(data)
    })

    // --- Presence ---

    socket.on(LISTEN_EVENTS.PRESENCE, (data: PresenceEvent) => {
      const s = useWorkflowSyncStore.getState()
      s.updateUsers(data.users)
      s.setNodeLocks(data.nodeLocks)
    })

    // --- Cursor Moved (from other users) ---

    socket.on(LISTEN_EVENTS.CURSOR_MOVED, (data: CursorMovedEvent) => {
      // Don't track our own cursor
      const currentUserId = useWorkflowSyncStore.getState().currentUserId
      if (data.userId !== currentUserId) {
        useWorkflowSyncStore.getState().updateRemoteCursor(data)
      }
    })

    // --- User Idle Changed (from other users) ---

    socket.on(LISTEN_EVENTS.USER_IDLE_CHANGED, (data: UserIdleChangedEvent) => {
      useWorkflowSyncStore.getState().updateUserIdleState(data.userId, data.isIdle)
    })

    // --- Locking ---

    socket.on(LISTEN_EVENTS.LOCK_ACK, (data: LockAckEvent) => {
      useWorkflowSyncStore.getState().addMyLock(data.nodeId)
    })

    socket.on(LISTEN_EVENTS.LOCK_DENIED, (data: LockDeniedEvent) => {
      console.warn('[useWorkflowSocket] Lock denied:', data)
    })

    socket.on(LISTEN_EVENTS.LOCK_ACQUIRED, (data: LockAcquiredEvent) => {
      useWorkflowSyncStore.getState().setLock(data.nodeId, data.userId)
    })

    socket.on(LISTEN_EVENTS.LOCK_RELEASED, (data: LockReleasedEvent) => {
      useWorkflowSyncStore.getState().removeLock(data.nodeId)
    })

    socket.on(LISTEN_EVENTS.UNLOCK_ACK, (data: UnlockAckEvent) => {
      useWorkflowSyncStore.getState().removeMyLock(data.nodeId)
    })

    socket.on(LISTEN_EVENTS.LOCKS_RELEASED, (data: LocksReleasedEvent) => {
      const s = useWorkflowSyncStore.getState()
      data.nodeIds.forEach((nodeId) => s.removeLock(nodeId))
    })

    // --- Workflow Deleted ---

    socket.on(LISTEN_EVENTS.WORKFLOW_DELETED, (data: WorkflowDeletedEvent) => {
      // Reset workflow-specific state and notify - the component should handle navigation
      // Use resetWorkflowState() to preserve workflowList (server will send updated list)
      useWorkflowSyncStore.getState().resetWorkflowState()
      callbacksRef.current.onWorkflowDeleted?.(data)
    })

    // --- Persistence ---

    socket.on(LISTEN_EVENTS.SAVED, (data: SavedEvent) => {
      const s = useWorkflowSyncStore.getState()
      s.setLastSyncedAt(data.savedAt)
      s.setSaving(false)
    })

    // --- Workflow List (organization-wide) ---

    socket.on(LISTEN_EVENTS.WORKFLOWS_LIST, (data: WorkflowsListEvent) => {
      useWorkflowSyncStore.getState().setWorkflowList(data.workflows, data.total)
    })

    // --- Broadcast Events (from other users) ---

    const broadcastEvents = [
      LISTEN_EVENTS.NODE_ADDED,
      LISTEN_EVENTS.NODE_DELETED,
      LISTEN_EVENTS.NODE_UPDATED,
      LISTEN_EVENTS.NODE_MOVED,
      LISTEN_EVENTS.NODES_MOVED,
      LISTEN_EVENTS.NODE_DUPLICATED,
      LISTEN_EVENTS.EDGE_CONNECTED,
      LISTEN_EVENTS.EDGE_DISCONNECTED,
      LISTEN_EVENTS.INPUT_PARAMS_UPDATED,
      LISTEN_EVENTS.WORKFLOW_METADATA_UPDATED,
    ]

    broadcastEvents.forEach((eventName) => {
      socket.on(eventName, (data: BroadcastEvent) => {
        const s = useWorkflowSyncStore.getState()
        s.setVersion(data.version)
        // Store the external update for components to consume
        s.setExternalUpdate(data)
        callbacksRef.current.onExternalUpdate?.(data)
      })
    })

    // --- Composer External Updates (from other users using Composer) ---

    socket.on(LISTEN_EVENTS.WORKFLOW_EXTERNAL_UPDATED, (data: WorkflowExternalUpdatedEvent) => {
      const s = useWorkflowSyncStore.getState()
      // Update version
      s.setVersion(data.version)
      if (consumePendingLayoutEcho(data.workflowId, data.source)) return
      // Update the loaded workflow with new data
      if (data.workflow) {
        // Ensure state_schema has a default value if not provided.
        // Mirror the JOINED handler's input merge: when the broadcast carries
        // a values bag (composer-driven), expose it as inputParameters so the
        // Start Node form repopulates live without a refresh.
        const workflowData = {
          ...data.workflow,
          state_schema: data.workflow.state_schema ?? {},
          ...(data.input !== undefined ? { inputParameters: data.input } : {}),
        }
        // Preserve existing live_deployment_id - external updates don't change it
        s.setLoadedWorkflow(workflowData, data.version, s.loadedWorkflowLiveDeploymentId)
      }
      // Notify via callback
      callbacksRef.current.onComposerUpdate?.(data)
    })
  }, []) // No dependencies - uses getState() for all store access

  /**
   * Remove all event listeners from socket
   */
  const removeEventListeners = useCallback((socket: Socket) => {
    const allEvents = [
      LISTEN_EVENTS.JOINED,
      LISTEN_EVENTS.LEFT,
      LISTEN_EVENTS.ACK,
      LISTEN_EVENTS.CONFLICT,
      LISTEN_EVENTS.ERROR,
      LISTEN_EVENTS.PRESENCE,
      LISTEN_EVENTS.CURSOR_MOVED,
      LISTEN_EVENTS.USER_IDLE_CHANGED,
      LISTEN_EVENTS.LOCK_ACK,
      LISTEN_EVENTS.LOCK_DENIED,
      LISTEN_EVENTS.LOCK_ACQUIRED,
      LISTEN_EVENTS.LOCK_RELEASED,
      LISTEN_EVENTS.UNLOCK_ACK,
      LISTEN_EVENTS.LOCKS_RELEASED,
      LISTEN_EVENTS.SAVED,
      LISTEN_EVENTS.WORKFLOW_DELETED,
      LISTEN_EVENTS.WORKFLOW_EXTERNAL_UPDATED,
      LISTEN_EVENTS.WORKFLOWS_LIST,
      LISTEN_EVENTS.NODE_ADDED,
      LISTEN_EVENTS.NODE_DELETED,
      LISTEN_EVENTS.NODE_UPDATED,
      LISTEN_EVENTS.NODE_MOVED,
      LISTEN_EVENTS.NODES_MOVED,
      LISTEN_EVENTS.NODE_DUPLICATED,
      LISTEN_EVENTS.EDGE_CONNECTED,
      LISTEN_EVENTS.EDGE_DISCONNECTED,
      LISTEN_EVENTS.INPUT_PARAMS_UPDATED,
      LISTEN_EVENTS.WORKFLOW_METADATA_UPDATED,
    ]

    allEvents.forEach((event) => socket.off(event))
  }, [])

  /**
   * Connect and join workflow
   *
   * Connection flow:
   * 1. Connect to WebSocket server (token + organizationId required)
   * 2. Emit join-workflow with workflowId
   * 3. Server tracks the workflow context for subsequent operations
   */
  const connect = useCallback(async () => {
    if (!workflowId) {
      console.warn('[useWorkflowSocket] No workflowId provided')
      return
    }

    if (!organizationId) {
      console.warn('[useWorkflowSocket] No organizationId provided')
      return
    }

    // If switching to a different workflow, clear the old workflow data first
    // This ensures loading state is shown and canvas doesn't render stale data
    if (globalJoinedWorkflowId !== null && globalJoinedWorkflowId !== workflowId) {
      globalJoinedWorkflowId = null // Clear ref to allow rejoining
      const s = useWorkflowSyncStore.getState()
      s.clearLoadedWorkflow()
      s.setNotFound(false) // Reset notFound for new workflow
    }

    // Check if already joined this specific workflow
    // Also check if loadedWorkflow exists - if ref is set but no data, previous attempt failed
    const currentLoadedWorkflow = useWorkflowSyncStore.getState().loadedWorkflow
    if (globalJoinedWorkflowId === workflowId && currentLoadedWorkflow !== null) {
      return
    }

    // Use ref for immediate check to prevent race conditions
    if (isConnectingRef.current) {
      return
    }

    // Get fresh state from store
    const currentState = useWorkflowSyncStore.getState()

    // Prevent multiple concurrent connections to same workflow
    if ((currentState.isConnecting || currentState.isConnected) && currentState.workflowId === workflowId) {
      return
    }

    // Set refs immediately to prevent race conditions
    isConnectingRef.current = true
    globalJoinedWorkflowId = workflowId // Set BEFORE async operations
    useWorkflowSyncStore.getState().setConnecting(true)

    try {
      // Connect to server - token and organizationId required
      const socket = await socketClient.connect(organizationId)

      // Always remove old listeners before adding new ones (even for same socket)
      removeEventListeners(socket)

      socketRef.current = socket
      socketClient.setCurrentWorkflowId(workflowId)

      // Setup event listeners
      setupEventListeners(socket)

      // Join workflow room - this establishes the workflow context
      // Safety check: ensure socket is still connected before emitting
      if (!socket.connected) {
        console.error('[useWorkflowSocket] Socket disconnected before join-workflow could be emitted!')
        globalJoinedWorkflowId = null
        const s = useWorkflowSyncStore.getState()
        s.setConnecting(false)
        s.setConnectionError(new Error('Socket disconnected unexpectedly'))
        return
      }

      socket.emit(EMIT_EVENTS.JOIN_WORKFLOW, { workflowId })

      // Schedule join retry in case 'joined' response never arrives
      globalJoinRetryCount = 0
      const scheduleJoinRetry = () => {
        if (globalJoinRetryTimeout) {
          clearTimeout(globalJoinRetryTimeout)
        }
        globalJoinRetryTimeout = setTimeout(() => {
          globalJoinRetryTimeout = null
          const currentLoaded = useWorkflowSyncStore.getState().loadedWorkflow
          // If workflow data already loaded, no need to retry
          if (currentLoaded !== null) return
          // If socket disconnected, don't retry
          if (!socket.connected) return
          // If we switched to a different workflow, don't retry
          if (globalJoinedWorkflowId !== workflowId) return

          globalJoinRetryCount++
          if (globalJoinRetryCount <= SOCKET_CONFIG.JOIN_MAX_RETRIES) {
            console.warn(`[useWorkflowSocket] Join retry ${globalJoinRetryCount}/${SOCKET_CONFIG.JOIN_MAX_RETRIES} for:`, workflowId)
            socket.emit(EMIT_EVENTS.JOIN_WORKFLOW, { workflowId })
            scheduleJoinRetry() // Schedule next retry
          } else {
            console.error('[useWorkflowSocket] Max join retries reached, giving up for:', workflowId)
            const rs = useWorkflowSyncStore.getState()
            rs.setConnectionError(new Error('Failed to join workflow after multiple retries'))
            rs.setConnecting(false)
          }
        }, SOCKET_CONFIG.JOIN_TIMEOUT)
      }
      scheduleJoinRetry()

      const s = useWorkflowSyncStore.getState()
      s.setWorkflowId(workflowId)
      s.setConnected(true)
      s.setConnecting(false)
    } catch (error) {
      console.error('[useWorkflowSocket] Connection failed:', error)
      console.error('[useWorkflowSocket] Error stack:', error instanceof Error ? error.stack : 'N/A')
      const s = useWorkflowSyncStore.getState()
      s.setConnectionError(error as Error)
      s.setConnecting(false)
      globalJoinedWorkflowId = null // Reset on failure
    } finally {
      isConnectingRef.current = false
    }
  }, [workflowId, organizationId, setupEventListeners, removeEventListeners])

  /**
   * Disconnect and leave workflow
   * Note: Uses resetWorkflowState() instead of reset() to preserve organization-wide
   * data like workflowList across workflow navigation
   */
  const disconnect = useCallback(() => {
    const socket = socketRef.current

    if (socket) {
      socket.emit(EMIT_EVENTS.LEAVE_WORKFLOW)
      removeEventListeners(socket)
    }

    socketClient.setCurrentWorkflowId(null)
    useWorkflowSyncStore.getState().resetWorkflowState()
    socketRef.current = null
    isConnectingRef.current = false
    globalJoinedWorkflowId = null
    globalIsIdleDisconnected = false
    if (globalJoinRetryTimeout) {
      clearTimeout(globalJoinRetryTimeout)
      globalJoinRetryTimeout = null
    }
    globalJoinRetryCount = 0
  }, [removeEventListeners])

  /**
   * Disconnect for idle state (lighter cleanup, keeps loadedWorkflow)
   * This allows the UI to show "Away" status instead of loading screen
   * Also clears remote cursors to save memory (they're stale anyway)
   */
  const disconnectForIdle = useCallback(() => {
    const socket = socketRef.current

    if (socket) {
      // Leave workflow room and disconnect
      socket.emit(EMIT_EVENTS.LEAVE_WORKFLOW)
      removeEventListeners(socket)
      socket.disconnect()
    }

    const s = useWorkflowSyncStore.getState()
    s.setConnected(false)
    s.setConnecting(false)
    // Clear remote cursors - they're stale since we disconnected (saves memory)
    s.clearRemoteCursors()
    // Don't reset the store - keep loadedWorkflow so UI shows "Away" instead of loading

    socketRef.current = null
    globalJoinedWorkflowId = null // Allow reconnect
    globalIsIdleDisconnected = true
    if (globalJoinRetryTimeout) {
      clearTimeout(globalJoinRetryTimeout)
      globalJoinRetryTimeout = null
    }
    globalJoinRetryCount = 0
  }, [removeEventListeners])

  /**
   * Reconnect from idle state
   */
  const reconnectFromIdle = useCallback(() => {
    if (globalIsIdleDisconnected) {
      globalIsIdleDisconnected = false
      connect()
    }
  }, [connect])

  /**
   * Handle idle state change - disconnect on idle, reconnect on active
   */
  const handleIdleChange = useCallback((idle: boolean) => {
    if (idle) {
      // Going idle - disconnect if currently connected
      const socket = socketRef.current
      if (socket?.connected) {
        disconnectForIdle()
      }
    } else {
      // Becoming active - reconnect if we disconnected due to idle
      reconnectFromIdle()
    }
  }, [disconnectForIdle, reconnectFromIdle])

  /**
   * Generic emit function with optimistic update support
   */
  const emit = useCallback(
    <T extends Record<string, unknown>>(
      event: string,
      payload: T
    ): string | null => {
      const socket = socketRef.current

      if (!socket?.connected) {
        console.warn('[useWorkflowSocket] Not connected, cannot emit')
        return null
      }

      const operationId = nanoid()
      useWorkflowSyncStore.getState().setSaving(true)

      socket.emit(event, payload)
      return operationId
    },
    []
  )

  // --- Emit Functions ---
  // All emit functions use versionRef.current to avoid depending on reactive version value

  const emitNodeAdd = useCallback(
    (node: NodeAddEvent['payload']['node']) => {
      return emit(EMIT_EVENTS.NODE_ADD, {
        type: 'node:add',
        version: versionRef.current,
        payload: { node },
      } satisfies NodeAddEvent)
    },
    [emit]
  )

  const emitNodeDelete = useCallback(
    (nodeId: string) => {
      return emit(EMIT_EVENTS.NODE_DELETE, {
        type: 'node:delete',
        version: versionRef.current,
        payload: { nodeId },
      } satisfies NodeDeleteEvent)
    },
    [emit]
  )

  const emitNodesDelete = useCallback(
    (nodeIds: string[]) => {
      return emit(EMIT_EVENTS.NODES_DELETE, {
        type: 'nodes:delete',
        version: versionRef.current,
        payload: { nodeIds },
      } satisfies NodesDeleteEvent)
    },
    [emit]
  )

  const emitNodeUpdate = useCallback(
    (nodeId: string, updates: NodeUpdateEvent['payload']['updates']) => {
      return emit(EMIT_EVENTS.NODE_UPDATE, {
        type: 'node:update',
        version: versionRef.current,
        payload: { nodeId, updates },
      } satisfies NodeUpdateEvent)
    },
    [emit]
  )

  const emitNodeMove = useCallback(
    (nodeId: string, position: { x: number; y: number }) => {
      return emit(EMIT_EVENTS.NODE_MOVE, {
        type: 'node:move',
        version: versionRef.current,
        payload: { nodeId, position },
      } satisfies NodeMoveEvent)
    },
    [emit]
  )

  const emitNodesMove = useCallback(
    (moves: Array<{ nodeId: string; position: { x: number; y: number } }>) => {
      return emit(EMIT_EVENTS.NODES_MOVE, {
        type: 'nodes:move',
        version: versionRef.current,
        payload: { moves },
      } satisfies NodesMoveEvent)
    },
    [emit]
  )

  const emitNodeDuplicate = useCallback(
    (sourceNodeId: string, newNode: { id: string; name?: string; x: number; y: number }) => {
      return emit(EMIT_EVENTS.NODE_DUPLICATE, {
        type: 'node:duplicate',
        version: versionRef.current,
        payload: { sourceNodeId, newNode },
      } satisfies NodeDuplicateEvent)
    },
    [emit]
  )

  const emitNodeToggleEnabled = useCallback(
    (nodeId: string, enabled: boolean) => {
      return emit(EMIT_EVENTS.NODE_TOGGLE_ENABLED, {
        type: 'node:toggle-enabled',
        version: versionRef.current,
        payload: { nodeId, enabled },
      } satisfies NodeToggleEnabledEvent)
    },
    [emit]
  )

  const emitEdgeConnect = useCallback(
    (source: string, target?: string, sourceHandle?: string, condition?: EdgeConnectEvent['payload']['condition']) => {
      const payload: EdgeConnectEvent['payload'] = { source, sourceHandle }
      if (target) payload.target = target
      if (condition) payload.condition = condition
      return emit(EMIT_EVENTS.EDGE_CONNECT, {
        type: 'edge:connect',
        version: versionRef.current,
        payload,
      } satisfies EdgeConnectEvent)
    },
    [emit]
  )

  const emitEdgeDisconnect = useCallback(
    (source: string, target?: string, sourceHandle?: string, condition?: EdgeDisconnectEvent['payload']['condition']) => {
      const payload: EdgeDisconnectEvent['payload'] = { source, sourceHandle }
      if (target) payload.target = target
      if (condition) payload.condition = condition
      return emit(EMIT_EVENTS.EDGE_DISCONNECT, {
        type: 'edge:disconnect',
        version: versionRef.current,
        payload,
      } satisfies EdgeDisconnectEvent)
    },
    [emit]
  )

  const emitInputParamsUpdate = useCallback(
    (inputParameters: InputParamsUpdateEvent['payload']['inputParameters']) => {
      return emit(EMIT_EVENTS.INPUT_PARAMS_UPDATE, {
        type: 'input-params:update',
        version: versionRef.current,
        payload: { inputParameters },
      } satisfies InputParamsUpdateEvent)
    },
    [emit]
  )

  const emitMetadataUpdate = useCallback(
    (metadata: WorkflowMetadataUpdateEvent['payload']) => {
      return emit(EMIT_EVENTS.WORKFLOW_METADATA_UPDATE, {
        type: 'workflow:metadata-update',
        version: versionRef.current,
        payload: metadata,
      } satisfies WorkflowMetadataUpdateEvent)
    },
    [emit]
  )

  const emitBatch = useCallback(
    (operations: BatchOperationEvent['payload']['operations']) => {
      return emit(EMIT_EVENTS.BATCH, {
        type: 'batch',
        version: versionRef.current,
        payload: { operations },
      } satisfies BatchOperationEvent)
    },
    [emit]
  )

  // Debounced cursor emit (for node hover)
  const cursorTimeoutRef = useRef<NodeJS.Timeout | null>(null)
  const emitCursor = useCallback((nodeId: string | null) => {
    // Clear previous timeout
    if (cursorTimeoutRef.current) {
      clearTimeout(cursorTimeoutRef.current)
    }
    // Set new timeout for debounced emit
    cursorTimeoutRef.current = setTimeout(() => {
      const socket = socketRef.current
      if (socket?.connected) {
        socket.emit(EMIT_EVENTS.CURSOR, { nodeId })
      }
    }, SOCKET_CONFIG.CURSOR_DEBOUNCE)
  }, [])

  // Cleanup cursor timeout on unmount
  useEffect(() => {
    return () => {
      if (cursorTimeoutRef.current) {
        clearTimeout(cursorTimeoutRef.current)
        cursorTimeoutRef.current = null
      }
    }
  }, [])

  // Throttled cursor move emit (for canvas position tracking). Leading-edge +
  // trailing flush: the final resting position is always delivered, even when
  // the last move lands inside a throttle window — otherwise remote cursors
  // freeze at a stale intermediate point.
  const lastCursorMoveRef = useRef<number>(0)
  const cursorMoveTrailingRef = useRef<NodeJS.Timeout | null>(null)
  const latestCursorMovePayloadRef = useRef<CursorMovePayload | null>(null)
  const emitCursorMove = useCallback((payload: CursorMovePayload) => {
    latestCursorMovePayloadRef.current = payload

    const flush = () => {
      lastCursorMoveRef.current = Date.now()
      cursorMoveTrailingRef.current = null
      const socket = socketRef.current
      const latest = latestCursorMovePayloadRef.current
      if (socket?.connected && latest) {
        socket.emit(EMIT_EVENTS.CURSOR_MOVE, latest)
      }
    }

    const elapsed = Date.now() - lastCursorMoveRef.current
    if (elapsed >= SOCKET_CONFIG.CURSOR_DEBOUNCE) {
      if (cursorMoveTrailingRef.current) {
        clearTimeout(cursorMoveTrailingRef.current)
        cursorMoveTrailingRef.current = null
      }
      flush()
    } else if (!cursorMoveTrailingRef.current) {
      cursorMoveTrailingRef.current = setTimeout(flush, SOCKET_CONFIG.CURSOR_DEBOUNCE - elapsed)
    }
  }, [])

  // Clear any pending trailing cursor-move emit on unmount.
  useEffect(() => () => {
    if (cursorMoveTrailingRef.current) {
      clearTimeout(cursorMoveTrailingRef.current)
      cursorMoveTrailingRef.current = null
    }
  }, [])

  // Lock functions
  const requestLock = useCallback(
    (nodeId: string): Promise<boolean> => {
      return new Promise((resolve) => {
        const socket = socketRef.current
        if (!socket?.connected) {
          resolve(false)
          return
        }

        let timeoutId: NodeJS.Timeout | null = null
        let resolved = false

        const cleanup = () => {
          if (timeoutId) {
            clearTimeout(timeoutId)
            timeoutId = null
          }
          socket.off(LISTEN_EVENTS.LOCK_ACK, onAck)
          socket.off(LISTEN_EVENTS.LOCK_DENIED, onDenied)
        }

        const onAck = (data: LockAckEvent) => {
          if (data.nodeId === nodeId && !resolved) {
            resolved = true
            cleanup()
            useWorkflowSyncStore.getState().addMyLock(nodeId)
            resolve(true)
          }
        }

        const onDenied = (data: LockDeniedEvent) => {
          if (data.nodeId === nodeId && !resolved) {
            resolved = true
            cleanup()
            resolve(false)
          }
        }

        socket.on(LISTEN_EVENTS.LOCK_ACK, onAck)
        socket.on(LISTEN_EVENTS.LOCK_DENIED, onDenied)

        socket.emit(EMIT_EVENTS.LOCK, { nodeId })

        // Timeout after 5 seconds
        timeoutId = setTimeout(() => {
          if (!resolved) {
            resolved = true
            cleanup()
            resolve(false)
          }
        }, 5000)
      })
    },
    []
  )

  const releaseLock = useCallback((nodeId: string) => {
    const socket = socketRef.current
    if (socket?.connected) {
      socket.emit(EMIT_EVENTS.UNLOCK, { nodeId })
      useWorkflowSyncStore.getState().removeMyLock(nodeId)
    }
  }, [])

  // Connect on mount, disconnect on unmount
  // Both workflowId and organizationId are required
  // Use a timeout to handle React StrictMode's immediate unmount/remount cycle
  useEffect(() => {
    // Cancel any pending cleanup from StrictMode's previous unmount
    if (globalCleanupTimeout) {
      clearTimeout(globalCleanupTimeout)
      globalCleanupTimeout = null
    }

    if (workflowId && organizationId) {
      connect()
    }

    // Capture current workflowId for cleanup
    const currentWorkflowId = workflowId

    return () => {
      // Delay disconnect to handle React StrictMode's immediate remount
      // If the component remounts quickly (StrictMode), the timeout will be cleared
      globalCleanupTimeout = setTimeout(() => {
        // Check INSIDE the timeout if we've switched to a different workflow
        // If joinedWorkflowIdRef has a DIFFERENT value, we've already joined another workflow
        // and should NOT send leave-workflow (it would leave the new workflow!)
        const currentJoinedId = globalJoinedWorkflowId
        if (currentJoinedId !== null && currentJoinedId !== currentWorkflowId) {
          globalCleanupTimeout = null
          return
        }

        disconnect()
        globalCleanupTimeout = null
      }, 100)
    }
  }, [workflowId, organizationId]) // eslint-disable-line react-hooks/exhaustive-deps

  // Subscribe to connection state changes
  useEffect(() => {
    const unsubscribe = socketClient.onConnectionStateChange((state) => {
      const s = useWorkflowSyncStore.getState()
      s.setConnected(state.isConnected)
      s.setConnecting(state.isConnecting)
      s.setConnectionError(state.error)
    })

    return unsubscribe
  }, [])

  // Cleanup stale cursors periodically (every 30 seconds)
  useEffect(() => {
    if (!isConnected) return

    const CLEANUP_INTERVAL = 30000 // 30 seconds
    const intervalId = setInterval(() => {
      useWorkflowSyncStore.getState().cleanupStaleCursors()
    }, CLEANUP_INTERVAL)

    return () => clearInterval(intervalId)
  }, [isConnected])

  // Idle detection - disconnects on idle, reconnects on active
  const { isIdle } = useIdleDetection({
    onIdleChange: handleIdleChange,
  })

  return {
    // Connection state (from selective subscriptions)
    isConnected,
    isConnecting,
    connectionError,

    // Workflow state (from selective subscriptions)
    version,
    isSaving,
    lastSyncedAt,

    // Presence (from selective subscriptions)
    users,
    nodeLocks,

    // Connection actions
    connect,
    disconnect,

    // Node emit functions
    emitNodeAdd,
    emitNodeDelete,
    emitNodesDelete,
    emitNodeUpdate,
    emitNodeMove,
    emitNodesMove,
    emitNodeDuplicate,
    emitNodeToggleEnabled,

    // Edge emit functions
    emitEdgeConnect,
    emitEdgeDisconnect,

    // Workflow emit functions
    emitInputParamsUpdate,
    emitMetadataUpdate,
    emitBatch,

    // Cursor
    emitCursor,
    emitCursorMove,
    remoteCursors,

    // Locking (from selective subscriptions - these are stable function references)
    requestLock,
    releaseLock,
    isNodeLockedByOther,
    getNodeLockOwner,
    isMyLock,

    // Idle state
    isIdle,
  }
}
