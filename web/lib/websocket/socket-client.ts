// Modified for the self-hosted version of ModuleX.
/**
 * Socket.io Client Singleton for Workflow Collaboration
 *
 * Manages a single WebSocket connection to the ModuleX WebSocket server.
 * Uses lazy initialization and automatic reconnection with exponential backoff.
 */

import { io, Socket } from 'socket.io-client'
import { SOCKET_CONFIG, LISTEN_EVENTS } from './constants'
import type { SocketConnectionState } from './types'

type ConnectionStateListener = (state: SocketConnectionState) => void

/**
 * Singleton WebSocket client for workflow collaboration
 */
class WorkflowSocketClient {
  private socket: Socket | null = null
  private currentOrganizationId: string | null = null
  private reconnectAttempts = 0
  private connectionStateListeners = new Set<ConnectionStateListener>()
  private currentWorkflowId: string | null = null

  private connectionState: SocketConnectionState = {
    isConnected: false,
    isConnecting: false,
    error: null,
    reconnectAttempts: 0,
  }

  /**
   * Get the WebSocket server URL from environment
   */
  private getWsHost(): string {
    return window.location.origin
  }

  /**
   * Update connection state and notify listeners
   */
  private updateConnectionState(updates: Partial<SocketConnectionState>) {
    this.connectionState = { ...this.connectionState, ...updates }
    this.connectionStateListeners.forEach((listener) =>
      listener(this.connectionState)
    )
  }

  /**
   * Subscribe to connection state changes
   */
  onConnectionStateChange(listener: ConnectionStateListener): () => void {
    this.connectionStateListeners.add(listener)
    // Immediately call with current state
    listener(this.connectionState)

    return () => {
      this.connectionStateListeners.delete(listener)
    }
  }

  /**
   * Connect to the WebSocket server
   *
   * Requires auth token and organizationId. Workflow context is established
   * via join-workflow event after connection.
   *
   * @param organizationId - The organization ID (required for auth)
   * @returns The socket instance
   * @throws Error if no auth token or WS host not configured
   */
  async connect(organizationId: string): Promise<Socket> {

    // Reuse the live socket ONLY if it is bound to the same org. The org is baked
    // into the io() auth payload at creation, so after an org switch the existing
    // socket is authed to the PREVIOUS org and must be torn down and recreated —
    // otherwise it stays in the old org's rooms and never receives the new org's
    // events (e.g. workflows_list).
    if (this.socket?.connected && this.currentOrganizationId === organizationId) {
      return this.socket
    }

    // Switching orgs invalidates any joined workflow room: the previous workflow
    // belongs to the old org, so drop it to prevent a cross-org auto-rejoin in
    // the reconnect's 'connect' handler.
    if (this.currentOrganizationId !== organizationId) {
      this.currentWorkflowId = null
    }

    // If already connecting, wait and return
    if (this.connectionState.isConnecting) {
      return new Promise((resolve, reject) => {
        let resolved = false
        const checkInterval = setInterval(() => {
          if (resolved) return
          if (this.socket?.connected) {
            resolved = true
            clearInterval(checkInterval)
            clearTimeout(timeoutId)
            resolve(this.socket)
          } else if (!this.connectionState.isConnecting) {
            resolved = true
            clearInterval(checkInterval)
            clearTimeout(timeoutId)
            reject(new Error('Connection failed'))
          }
        }, 100)

        // Timeout after 10 seconds
        const timeoutId = setTimeout(() => {
          if (resolved) return
          resolved = true
          clearInterval(checkInterval)
          reject(new Error('Connection timeout'))
        }, 10000)
      })
    }

    this.updateConnectionState({
      isConnecting: true,
      error: null,
    })

    try {
      const wsHost = this.getWsHost()

      // Disconnect existing socket if any
      if (this.socket) {
        this.socket.disconnect()
        this.socket = null
      }

      this.currentOrganizationId = organizationId

      // Create new socket connection with token and organizationId
      // Workflow context is established via join-workflow event
      this.socket = io(wsHost, {
        transports: ['websocket', 'polling'],
        auth: { organizationId },
        reconnection: true,
        reconnectionAttempts: SOCKET_CONFIG.RECONNECT_ATTEMPTS,
        reconnectionDelay: SOCKET_CONFIG.RECONNECT_BASE_DELAY,
        reconnectionDelayMax: SOCKET_CONFIG.RECONNECT_MAX_DELAY,
        timeout: 10000,
      })

      // Setup connection event handlers
      this.setupEventHandlers()

      // Wait for connection
      return new Promise((resolve, reject) => {
        let resolved = false

        const cleanup = () => {
          this.socket?.off('connect', onConnect)
          this.socket?.off('connect_error', onError)
          clearTimeout(timeoutId)
        }

        const onConnect = () => {
          if (resolved) return
          resolved = true
          cleanup()
          resolve(this.socket!)
        }

        const onError = (error: Error) => {
          if (resolved) return
          resolved = true
          cleanup()
          reject(error)
        }

        this.socket!.once('connect', onConnect)
        this.socket!.once('connect_error', onError)

        // Timeout
        const timeoutId = setTimeout(() => {
          if (resolved) return
          resolved = true
          cleanup()
          reject(new Error('Connection timeout'))
        }, 10000)
      })
    } catch (error) {
      this.updateConnectionState({
        isConnecting: false,
        isConnected: false,
        error: error as Error,
      })
      throw error
    }
  }

  /**
   * Setup socket event handlers
   */
  private setupEventHandlers() {
    if (!this.socket) return

    // Connection established
    this.socket.on(LISTEN_EVENTS.CONNECT, () => {
      this.reconnectAttempts = 0
      this.updateConnectionState({
        isConnected: true,
        isConnecting: false,
        error: null,
        reconnectAttempts: 0,
      })

      // Re-join workflow if we were in one
      if (this.currentWorkflowId) {
        this.socket?.emit('join-workflow', {
          workflowId: this.currentWorkflowId,
        })
      }
    })

    // Connection lost
    this.socket.on(LISTEN_EVENTS.DISCONNECT, (reason) => {
      this.updateConnectionState({
        isConnected: false,
        isConnecting: false,
      })

      // If server disconnected us, try to reconnect with fresh token
      if (reason === 'io server disconnect') {
        this.reconnect()
      }
    })

    // Connection error
    this.socket.on(LISTEN_EVENTS.CONNECT_ERROR, (error) => {
      console.error('[WebSocket] Connection error:', error.message)
      this.reconnectAttempts++
      this.updateConnectionState({
        isConnecting: false,
        error,
        reconnectAttempts: this.reconnectAttempts,
      })

      // If auth error, try refreshing token
      if (
        error.message.includes('auth') ||
        error.message.includes('token') ||
        error.message.includes('unauthorized')
      ) {
      }
    })
  }

  /**
   * Attempt to reconnect with fresh credentials
   */
  async reconnect(): Promise<Socket | null> {
    if (this.reconnectAttempts >= SOCKET_CONFIG.RECONNECT_ATTEMPTS) {
      console.error('[WebSocket] Max reconnection attempts reached')
      this.updateConnectionState({
        error: new Error('Max reconnection attempts reached'),
      })
      return null
    }

    // Calculate delay with exponential backoff
    const delay = Math.min(
      SOCKET_CONFIG.RECONNECT_BASE_DELAY *
        Math.pow(2, this.reconnectAttempts),
      SOCKET_CONFIG.RECONNECT_MAX_DELAY
    )

    await new Promise((resolve) => setTimeout(resolve, delay))

    try {
      if (!this.currentOrganizationId) {
        console.error('[WebSocket] Cannot reconnect: no organization ID')
        return null
      }
      return await this.connect(this.currentOrganizationId)
    } catch (error) {
      console.error('[WebSocket] Reconnection failed:', error)
      return null
    }
  }

  /**
   * Disconnect from the WebSocket server
   */
  disconnect() {
    if (this.socket) {
      this.socket.disconnect()
      this.socket = null
      this.currentOrganizationId = null
      this.currentWorkflowId = null
      this.reconnectAttempts = 0
      this.updateConnectionState({
        isConnected: false,
        isConnecting: false,
        error: null,
        reconnectAttempts: 0,
      })
    }
  }

  /**
   * Get the current socket instance
   */
  getSocket(): Socket | null {
    return this.socket
  }

  /**
   * Check if connected
   */
  isConnected(): boolean {
    return this.socket?.connected ?? false
  }

  /**
   * Get current connection state
   */
  getConnectionState(): SocketConnectionState {
    return { ...this.connectionState }
  }

  /**
   * Set the current workflow ID (for reconnection)
   */
  setCurrentWorkflowId(workflowId: string | null) {
    this.currentWorkflowId = workflowId
  }

  /**
   * Get the current workflow ID
   */
  getCurrentWorkflowId(): string | null {
    return this.currentWorkflowId
  }

  /**
   * Org the live socket is authenticated for. Consumers compare this against the
   * currently-selected org to decide whether a reuse is safe or a reconnect is
   * required after an org switch.
   */
  getOrganizationId(): string | null {
    return this.currentOrganizationId
  }
}

// Export singleton instance
export const socketClient = new WorkflowSocketClient()

// Export class for testing
export { WorkflowSocketClient }
