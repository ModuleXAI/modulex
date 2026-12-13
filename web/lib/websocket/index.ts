/**
 * WebSocket Module for Real-Time Workflow Collaboration
 *
 * This module provides all necessary exports for WebSocket communication
 * with the ModuleX server for real-time workflow editing.
 */

// Socket client singleton
export { socketClient, WorkflowSocketClient } from './socket-client'

// Types
export type {
  // Node/Edge types
  NodeType,
  NodeSchema,
  EdgeSchema,

  // User presence
  UserPresence,
  UserIdleChangedEvent,

  // Connection state
  SocketConnectionState,

  // Emit event payloads
  JoinWorkflowPayload,
  NodeAddEvent,
  NodeDeleteEvent,
  NodesDeleteEvent,
  NodeUpdateEvent,
  NodeMoveEvent,
  NodesMoveEvent,
  NodeDuplicateEvent,
  NodeToggleEnabledEvent,
  EdgeConnectEvent,
  EdgeDisconnectEvent,
  InputParamsUpdateEvent,
  WorkflowMetadataUpdateEvent,
  WorkflowCreateEvent,
  WorkflowDeleteEvent,
  WorkflowEvent,
  BatchOperationEvent,
  CursorPayload,
  CursorMovePayload,
  CursorMovedEvent,
  LockPayload,
  UnlockPayload,

  // Listen event payloads
  ConnectedEvent,
  JoinedEvent,
  LeftEvent,
  AckEvent,
  ConflictEvent,
  ErrorEvent,
  PresenceEvent,
  LockAckEvent,
  LockDeniedEvent,
  LockAcquiredEvent,
  LockReleasedEvent,
  UnlockAckEvent,
  LocksReleasedEvent,
  SavedEvent,
  WorkflowCreatedEvent,
  WorkflowDeletedEvent,
  WorkflowUpdatedExternallyEvent,
  WorkflowExternalSyncEvent,
  WorkflowExternalUpdatedEvent,

  // Broadcast events
  BroadcastEventBase,
  NodeAddedBroadcast,
  NodeDeletedBroadcast,
  NodeUpdatedBroadcast,
  NodeMovedBroadcast,
  NodesMovedBroadcast,
  NodeDuplicatedBroadcast,
  EdgeConnectedBroadcast,
  EdgeDisconnectedBroadcast,
  InputParamsUpdatedBroadcast,
  WorkflowMetadataUpdatedBroadcast,
  BroadcastEvent,

  // Optimistic updates
  PendingOperation,

  // Workflow list
  WorkflowListItem,
  WorkflowsListEvent,
} from './types'

// Constants
export {
  SOCKET_CONFIG,
  EMIT_EVENTS,
  LISTEN_EVENTS,
  ERROR_CODES,
  USER_COLORS,
  getUserColor,
} from './constants'
