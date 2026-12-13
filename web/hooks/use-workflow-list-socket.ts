'use client'

import { useEffect, useRef, useCallback, useState } from 'react'
import { Socket } from 'socket.io-client'
import {
  socketClient,
  EMIT_EVENTS,
  LISTEN_EVENTS,
  type WorkflowCreatedEvent,
  type WorkflowDeletedEvent,
  type WorkflowsListEvent,
} from '@/lib/websocket'
import { useWorkflowSyncStore } from '@/stores/workflow-sync-store'
import { track } from '@/lib/analytics'

interface UseWorkflowListSocketOptions {
  /** Callback when a new workflow is created (by anyone) */
  onWorkflowCreated?: (data: WorkflowCreatedEvent) => void
  /** Callback when a workflow is deleted (by anyone) */
  onWorkflowDeleted?: (data: WorkflowDeletedEvent) => void
}

interface UseWorkflowListSocketReturn {
  /** Whether connected to the WebSocket server */
  isConnected: boolean
  /** Whether currently connecting */
  isConnecting: boolean
  /** Create a new workflow via WebSocket */
  createWorkflow: () => Promise<WorkflowCreatedEvent | null>
  /** Delete a workflow via WebSocket */
  deleteWorkflow: (workflowId: string) => Promise<boolean>
  /** Request workflow list from server (for manual refresh or recovery) */
  requestWorkflowList: () => void
  /** Connect to WebSocket server */
  connect: () => Promise<void>
  /** Disconnect from WebSocket server */
  disconnect: () => void
}

/**
 * Hook for global workflow list operations via WebSocket.
 * Used for creating workflows and receiving workflow:created events.
 *
 * @param organizationId - The organization ID (required for auth)
 * @param options - Hook options
 */
export function useWorkflowListSocket(
  organizationId: string | null,
  options: UseWorkflowListSocketOptions = {}
): UseWorkflowListSocketReturn {
  const { onWorkflowCreated, onWorkflowDeleted } = options

  const [isConnected, setIsConnected] = useState(false)
  const [isConnecting, setIsConnecting] = useState(false)
  const socketRef = useRef<Socket | null>(null)
  const callbacksRef = useRef({ onWorkflowCreated, onWorkflowDeleted })
  const organizationIdRef = useRef(organizationId)

  // Update refs when they change
  useEffect(() => {
    callbacksRef.current = { onWorkflowCreated, onWorkflowDeleted }
  }, [onWorkflowCreated, onWorkflowDeleted])

  useEffect(() => {
    organizationIdRef.current = organizationId
  }, [organizationId])

  /**
   * Set up event listeners on the socket
   * Removes existing listeners first to prevent duplicates
   */
  const setupListeners = useCallback((socket: Socket) => {
    // Remove any existing listeners first to prevent duplicates
    socket.off(LISTEN_EVENTS.WORKFLOWS_LIST)
    socket.off(LISTEN_EVENTS.WORKFLOW_CREATED)
    socket.off(LISTEN_EVENTS.WORKFLOW_DELETED)

    // Listen for workflows_list event (real-time workflow list updates)
    socket.on(LISTEN_EVENTS.WORKFLOWS_LIST, (data: WorkflowsListEvent) => {
      useWorkflowSyncStore.getState().setWorkflowList(data.workflows, data.total)
    })

    // Listen for workflow:created events
    socket.on(LISTEN_EVENTS.WORKFLOW_CREATED, (data: WorkflowCreatedEvent) => {
      callbacksRef.current.onWorkflowCreated?.(data)
    })

    // Listen for workflow:deleted events
    socket.on(LISTEN_EVENTS.WORKFLOW_DELETED, (data: WorkflowDeletedEvent) => {
      callbacksRef.current.onWorkflowDeleted?.(data)
    })
  }, [])

  /**
   * Connect to WebSocket server
   */
  const connect = useCallback(async () => {
    if (!organizationIdRef.current) {
      console.warn('[useWorkflowListSocket] No organizationId provided')
      return
    }

    // Reuse the live socket only if it is bound to the CURRENT org. After an org
    // switch the singleton is still authed to the previous org, so fall through
    // and let socketClient.connect tear it down and reconnect with the new org.
    if (
      socketRef.current?.connected &&
      socketClient.getOrganizationId() === organizationIdRef.current
    ) {
      setupListeners(socketRef.current)
      setIsConnected(true)
      return
    }

    setIsConnecting(true)

    try {
      const socket = await socketClient.connect(organizationIdRef.current)
      socketRef.current = socket
      setIsConnected(true)

      // Set up listeners (removes existing ones first to prevent duplicates)
      setupListeners(socket)

      // Pull the (new org's) list explicitly. On an org switch the store was
      // reset to workflowListLoaded:false, so without this the sidebar would sit
      // on its skeleton until something else requested the list.
      socket.emit(EMIT_EVENTS.REQUEST_WORKFLOWS_LIST)
    } catch (error) {
      console.error('[useWorkflowListSocket] Connection failed:', error)
    } finally {
      setIsConnecting(false)
    }
  }, [setupListeners])

  /**
   * Disconnect from WebSocket server
   */
  const disconnect = useCallback(() => {
    const socket = socketRef.current
    if (socket) {
      socket.off(LISTEN_EVENTS.WORKFLOWS_LIST)
      socket.off(LISTEN_EVENTS.WORKFLOW_CREATED)
      socket.off(LISTEN_EVENTS.WORKFLOW_DELETED)
    }
    socketRef.current = null
    setIsConnected(false)
  }, [])

  /**
   * Create a new workflow via WebSocket
   * Returns a promise that resolves with the created workflow data
   */
  const createWorkflow = useCallback(async (): Promise<WorkflowCreatedEvent | null> => {
    // Ensure connected
    if (!socketRef.current?.connected) {
      if (!organizationIdRef.current) {
        console.warn('[useWorkflowListSocket] No organizationId, cannot create workflow')
        return null
      }
      await connect()
    }

    const socket = socketRef.current
    if (!socket?.connected) {
      console.warn('[useWorkflowListSocket] Not connected, cannot create workflow')
      return null
    }

    return new Promise<WorkflowCreatedEvent | null>((resolve) => {
      // One-time listener for our workflow creation
      const onCreated = (data: WorkflowCreatedEvent) => {
        socket.off(LISTEN_EVENTS.WORKFLOW_CREATED, onCreated)
        track('workflow_created', { workflow_id: data.workflowId })
        resolve(data)
      }

      socket.on(LISTEN_EVENTS.WORKFLOW_CREATED, onCreated)

      // Emit the create event
      socket.emit(EMIT_EVENTS.WORKFLOW_CREATE, {
        type: 'workflow:create',
        payload: {},
      })

      // Timeout after 10 seconds
      setTimeout(() => {
        socket.off(LISTEN_EVENTS.WORKFLOW_CREATED, onCreated)
        resolve(null)
      }, 10000)
    }).then((result) => {
      // After creation, explicitly request updated workflow list so sidebar reflects the new workflow
      if (result) {
        socket.emit(EMIT_EVENTS.REQUEST_WORKFLOWS_LIST)
      }
      return result
    })
  }, [connect])

  /**
   * Request workflow list from server
   * Useful for manual refresh or recovery from edge cases
   * Uses the singleton socketClient to work from any component
   */
  const requestWorkflowList = useCallback(() => {
    // Use singleton socket client to ensure we use the shared connection
    const socket = socketClient.getSocket()
    if (!socket?.connected) {
      console.warn('[useWorkflowListSocket] Not connected, cannot request workflow list')
      return
    }

    socket.emit(EMIT_EVENTS.REQUEST_WORKFLOWS_LIST)
  }, [])

  /**
   * Delete a workflow via WebSocket
   * Returns a promise that resolves with success status
   */
  const deleteWorkflow = useCallback(async (workflowId: string): Promise<boolean> => {
    // Ensure connected
    if (!socketRef.current?.connected) {
      if (!organizationIdRef.current) {
        console.warn('[useWorkflowListSocket] No organizationId, cannot delete workflow')
        return false
      }
      await connect()
    }

    const socket = socketRef.current
    if (!socket?.connected) {
      console.warn('[useWorkflowListSocket] Not connected, cannot delete workflow')
      return false
    }

    return new Promise((resolve) => {
      // One-time listener for workflow deletion
      const onDeleted = (data: WorkflowDeletedEvent) => {
        if (data.workflowId === workflowId) {
          socket.off(LISTEN_EVENTS.WORKFLOW_DELETED, onDeleted)
          track('workflow_deleted', { workflow_id: data.workflowId })
          resolve(true)
        }
      }

      socket.on(LISTEN_EVENTS.WORKFLOW_DELETED, onDeleted)

      // Emit the delete event
      socket.emit(EMIT_EVENTS.WORKFLOW_DELETE, {
        type: 'workflow:delete',
        payload: { workflowId },
      })

      // Timeout after 10 seconds
      setTimeout(() => {
        socket.off(LISTEN_EVENTS.WORKFLOW_DELETED, onDeleted)
        resolve(false)
      }, 10000)
    })
  }, [connect])

  // Subscribe to connection state changes
  useEffect(() => {
    const unsubscribe = socketClient.onConnectionStateChange((state) => {
      setIsConnected(state.isConnected)
      setIsConnecting(state.isConnecting)
    })

    return unsubscribe
  }, [])

  return {
    isConnected,
    isConnecting,
    createWorkflow,
    deleteWorkflow,
    requestWorkflowList,
    connect,
    disconnect,
  }
}
