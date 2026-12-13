/**
 * WebSocket Types for Real-Time Workflow Collaboration
 *
 * This module defines all TypeScript types for WebSocket communication
 * between the frontend and the ModuleX WebSocket server.
 */

// ============= Node Types =============

export type NodeType =
  | 'llm'
  | 'agent'
  | 'tool'
  | 'function'
  | 'transformer'
  /** @deprecated Split into if_else / llm_router / loop. Read-only; the backend keeps it as an alias for one deploy cycle. */
  | 'conditional'
  | 'if_else'
  | 'llm_router'
  | 'loop'
  /** @deprecated Removed type. Read-only; the backend still projects stored nodes and rejects them at compile. */
  | 'parallel'
  | 'interrupt'
  | 'guardrails'
  | 'knowledge'
  | 'files'
  | 'workflow'
  | 'manual_trigger'
  | 'schedule_trigger'
  | 'webhook_trigger'
  | 'api_trigger'
  | 'evaluator'
  | 'wait'
  | 'memory'
  | 'note'
  | 'response'

export interface NodeSchema {
  id: string
  type: NodeType
  name: string
  description?: string
  enabled: boolean
  x: number
  y: number
  parent_id?: string | null
  port_orientation?: 'horizontal' | 'vertical' | string
  render_height?: number | null
  config: Record<string, unknown>
  // Direct config properties (WebSocket format - backend sends these directly on node)
  llm_config?: Record<string, unknown>
  agent_config?: Record<string, unknown>
  tool_config?: Record<string, unknown>
  function_config?: Record<string, unknown>
  transformer_config?: Record<string, unknown>
  /** @deprecated Pre-split routing config. Read-only. */
  conditional_config?: Record<string, unknown>
  if_else_config?: Record<string, unknown>
  llm_router_config?: Record<string, unknown>
  /** The LoopConfig itself — one level shallower than the pre-split nesting. */
  loop_config?: Record<string, unknown>
  interrupt_config?: Record<string, unknown>
  guardrails_config?: Record<string, unknown>
  knowledge_config?: Record<string, unknown>
  files_config?: Record<string, unknown>
  sub_workflow_config?: Record<string, unknown>
  manual_trigger_config?: Record<string, unknown>
  schedule_trigger_config?: Record<string, unknown>
  webhook_trigger_config?: Record<string, unknown>
  api_trigger_config?: Record<string, unknown>
  evaluator_config?: Record<string, unknown>
  wait_config?: Record<string, unknown>
  memory_config?: Record<string, unknown>
  note_config?: Record<string, unknown>
  response_config?: Record<string, unknown>
}

export interface EdgeCondition {
  type?: string
  expression?: string
  branches?: Array<{ name: string; target: string; condition?: string }>
  routes?: Record<string, string>
  default?: string
  loop_config?: Record<string, unknown>
}

export interface EdgeSchema {
  source: string
  target?: string
  source_port?: string
  /** @deprecated Editing transport field; normalized reads use source_port. */
  sourceHandle?: string
  // Conditional edge properties (WebSocket format)
  edge_type?: 'conditional' | 'default'
  condition?: EdgeCondition
  route_map?: Record<string, string>
}

// ============= User Presence =============

export interface UserPresence {
  userId: string
  userName: string
  email: string
  color: string
  cursor: { nodeId: string } | null
  lockedNodeId: string | null
  isIdle: boolean
  connectedAt: string
  lastActivity: string
}

// User Idle Changed Event (from other users)
export interface UserIdleChangedEvent {
  userId: string
  userName: string
  isIdle: boolean
  workflowId?: string
}

// ============= Connection State =============

export interface SocketConnectionState {
  isConnected: boolean
  isConnecting: boolean
  error: Error | null
  reconnectAttempts: number
}

// ============= Emit Event Payloads =============

// Join/Leave Workflow
export interface JoinWorkflowPayload {
  workflowId: string
}

// Node Operations
export interface NodeAddEvent {
  type: 'node:add'
  version: number
  payload: {
    node: {
      id: string
      type: string
      name: string
      description?: string
      enabled?: boolean
      x: number
      y: number
      parent_id?: string | null
      port_orientation?: 'horizontal' | 'vertical'
      render_height?: number | null
      config: Record<string, unknown>
    }
  }
}

export interface NodeDeleteEvent {
  type: 'node:delete'
  version: number
  payload: {
    nodeId: string
  }
}

export interface NodesDeleteEvent {
  type: 'nodes:delete'
  version: number
  payload: {
    nodeIds: string[]
  }
}

export interface NodeUpdateEvent {
  type: 'node:update'
  version: number
  payload: {
    nodeId: string
    updates: {
      name?: string
      description?: string
      enabled?: boolean
      config?: Record<string, unknown>
      x?: number
      y?: number
      parent_id?: string | null
      port_orientation?: 'horizontal' | 'vertical'
      render_height?: number | null
    }
  }
}

export interface NodeMoveEvent {
  type: 'node:move'
  version: number
  payload: {
    nodeId: string
    position: { x: number; y: number }
  }
}

export interface NodesMoveEvent {
  type: 'nodes:move'
  version: number
  payload: {
    moves: Array<{
      nodeId: string
      position: { x: number; y: number }
    }>
  }
}

export interface NodeDuplicateEvent {
  type: 'node:duplicate'
  version: number
  payload: {
    sourceNodeId: string
    newNode: {
      id: string
      name?: string
      x: number
      y: number
    }
  }
}

export interface NodeToggleEnabledEvent {
  type: 'node:toggle-enabled'
  version: number
  payload: {
    nodeId: string
    enabled: boolean
  }
}

// Edge Operations
export interface EdgeConnectEvent {
  type: 'edge:connect'
  version: number
  payload: {
    source: string
    target?: string
    sourceHandle?: string
    condition?: EdgeCondition
  }
}

export interface EdgeDisconnectEvent {
  type: 'edge:disconnect'
  version: number
  payload: {
    source: string
    target?: string
    sourceHandle?: string
    condition?: EdgeCondition
  }
}

// Workflow Operations
export interface InputParamsUpdateEvent {
  type: 'input-params:update'
  version: number
  payload: {
    inputParameters: Record<
      string,
      {
        value: unknown
        type: 'string' | 'integer' | 'number' | 'boolean' | 'array' | 'object'
      }
    >
  }
}

export interface WorkflowMetadataUpdateEvent {
  type: 'workflow:metadata-update'
  version: number
  payload: {
    name?: string
    description?: string
    version?: string
    tags?: string[]
  }
}

// Workflow Create (global operation - no version needed)
export interface WorkflowCreateEvent {
  type: 'workflow:create'
  payload: Record<string, never> // Empty payload for auto-naming
}

// Workflow Delete
export interface WorkflowDeleteEvent {
  type: 'workflow:delete'
  payload: {
    workflowId: string
  }
}

// Batch Operations
export type WorkflowEvent =
  | NodeAddEvent
  | NodeDeleteEvent
  | NodesDeleteEvent
  | NodeUpdateEvent
  | NodeMoveEvent
  | NodesMoveEvent
  | NodeDuplicateEvent
  | NodeToggleEnabledEvent
  | EdgeConnectEvent
  | EdgeDisconnectEvent
  | InputParamsUpdateEvent
  | WorkflowMetadataUpdateEvent

export interface BatchOperationEvent {
  type: 'batch'
  version: number
  payload: {
    operations: WorkflowEvent[]
  }
}

// Cursor/Presence
export interface CursorPayload {
  nodeId: string | null
}

// Cursor Move (with canvas position)
export interface CursorMovePayload {
  x: number
  y: number
  nodeId?: string // Optional: which node the cursor is over
}

// Cursor Moved (broadcast from other users)
export interface CursorMovedEvent {
  workflowId: string
  userId: string
  userName: string
  color: string
  x: number
  y: number
  nodeId?: string
}

// Lock
export interface LockPayload {
  nodeId: string
}

export interface UnlockPayload {
  nodeId: string
}

// ============= Listen Event Payloads =============

// Connection
export interface ConnectedEvent {
  userId: string
  userName: string
  color: string
  organizationId: string
}

// Joined Workflow
export interface JoinedEvent {
  workflowId: string
  version: number
  workflow: {
    nodes: NodeSchema[]
    edges: EdgeSchema[]
    state_schema: Record<string, unknown>
    metadata?: {
      name?: string
      description?: string
      version?: string
      tags?: string[]
    }
    inputParameters?: Record<string, unknown>
    // Persisted START node position, flat at the workflow-schema top level.
    // Absent for legacy workflows (derive-if-absent fallback applies).
    start_position?: { x: number; y: number }
  }
  // Input parameters from backend (separate from workflow object)
  input?: Record<string, { type: string; value: unknown }>
  users: UserPresence[]
  nodeLocks: Record<string, string> // nodeId -> userId
  alreadyJoined?: boolean
  // Deployment info - always sent by backend (null if no deployment)
  liveDeploymentId: string | null
}

// Left Workflow
export interface LeftEvent {
  workflowId: string
  success: boolean
}

// Acknowledgment
export interface AckEvent {
  version: number
}

// Conflict
export interface ConflictEvent {
  yourVersion: number
  serverVersion: number
  resolution: 'rebase'
}

// Error
export interface ErrorEvent {
  code:
    | 'not_in_workflow'
    | 'room_not_found'
    | 'node_not_found'
    | 'edge_not_found'
    | 'workflow_not_found'
    | 'access_denied'
    | 'workflow_deleted'
    | 'patch_failed'
    | 'rate_limited'
  message: string
}

// Presence
export interface PresenceEvent {
  workflowId: string
  users: UserPresence[]
  nodeLocks: Record<string, string>
}

// Lock Events
export interface LockAckEvent {
  nodeId: string
}

export interface LockDeniedEvent {
  nodeId: string
  lockedBy: string
  lockedByName: string
  error?: string
}

export interface LockAcquiredEvent {
  workflowId: string
  nodeId: string
  userId: string
  userName: string
}

export interface LockReleasedEvent {
  workflowId: string
  nodeId: string
  userId: string
}

export interface UnlockAckEvent {
  nodeId: string
}

export interface LocksReleasedEvent {
  workflowId: string
  nodeIds: string[]
  userId: string
}

// Saved
export interface SavedEvent {
  workflowId: string
  version: number
  savedAt: string
  patchesCount: number
}

// Workflow Created (response to workflow:create)
export interface WorkflowCreatedEvent {
  workflowId: string
  workflow: {
    nodes: NodeSchema[]
    edges: EdgeSchema[]
    state_schema: Record<string, unknown>
    metadata?: {
      name?: string
      description?: string
      version?: string
      tags?: string[]
    }
    inputParameters?: Record<string, unknown>
  }
  version: number
  createdBy: {
    userId: string
    userName: string
    email: string
  }
  createdAt: string
}

// Workflow Deleted (broadcast to all users in room)
export interface WorkflowDeletedEvent {
  workflowId: string
  deletedBy: {
    userId: string
    userName: string
    email: string
  }
  deletedAt: string
}

// External Update
export interface WorkflowUpdatedExternallyEvent {
  workflowId: string
  message: string
}

// External Sync Event (emit to WS from Composer)
export interface WorkflowExternalSyncEvent {
  type: 'workflow:external-sync'
  workflowId: string
  source: 'composer'
  editVersion: number
  changesMade: Array<{
    action: string
    node_id?: string
    node_type?: string
    from?: string
    to?: string
    details?: string
  }>
  workflow: {
    nodes: NodeSchema[]
    edges: EdgeSchema[]
    metadata?: {
      name?: string
      description?: string
      version?: string
      tags?: string[]
    }
    state_schema?: Record<string, unknown>
  }
  // Composer-driven values bag for the Start Node input form. Same shape as
  // InputParamsUpdateEvent.payload.inputParameters and JoinedEvent.input.
  input?: Record<
    string,
    {
      value: unknown
      type: 'string' | 'integer' | 'number' | 'boolean' | 'array' | 'object'
    }
  >
}

// External Updated Event (listen from WS - broadcast to other users)
export interface WorkflowExternalUpdatedEvent {
  workflowId: string
  version: number
  source: 'composer' | 'layout'
  workflow: {
    nodes: NodeSchema[]
    edges: EdgeSchema[]
    metadata?: {
      name?: string
      description?: string
      version?: string
      tags?: string[]
    }
    state_schema?: Record<string, unknown>
  }
  // Forwarded by the WS server when the composer-driven sync carried an input
  // bag. Consumers should mirror the JOINED merge: write to inputParameters.
  input?: Record<
    string,
    {
      value: unknown
      type: 'string' | 'integer' | 'number' | 'boolean' | 'array' | 'object'
    }
  >
  updatedBy: {
    userId: string
    userName: string
  }
}

// ============= Broadcast Events =============

export interface BroadcastEventBase {
  type: string
  workflowId: string
  version: number
  userId: string
  userName?: string
}

export interface NodeAddedBroadcast extends BroadcastEventBase {
  type: 'node:added'
  payload: {
    node: NodeSchema
  }
}

export interface NodeDeletedBroadcast extends BroadcastEventBase {
  type: 'node:deleted'
  payload: {
    nodeId: string
    deletedEdges?: string[]
  }
}

export interface NodeUpdatedBroadcast extends BroadcastEventBase {
  type: 'node:updated'
  payload: {
    nodeId: string
    updates: {
      name?: string
      description?: string
      enabled?: boolean
      config?: Record<string, unknown>
      x?: number
      y?: number
      parent_id?: string | null
      port_orientation?: 'horizontal' | 'vertical'
      render_height?: number | null
    }
  }
}

export interface NodeMovedBroadcast extends BroadcastEventBase {
  type: 'node:moved'
  payload: {
    nodeId: string
    position: { x: number; y: number }
  }
}

export interface NodesMovedBroadcast extends BroadcastEventBase {
  type: 'nodes:moved'
  payload: {
    moves: Array<{
      nodeId: string
      position: { x: number; y: number }
    }>
  }
}

export interface NodeDuplicatedBroadcast extends BroadcastEventBase {
  type: 'node:duplicated'
  payload: {
    sourceNodeId: string
    newNode: NodeSchema
  }
}

export interface EdgeConnectedBroadcast extends BroadcastEventBase {
  type: 'edge:connected'
  payload: {
    edge: EdgeSchema
  }
}

export interface EdgeDisconnectedBroadcast extends BroadcastEventBase {
  type: 'edge:disconnected'
  payload: {
    source: string
    target: string
    sourceHandle?: string
  }
}

export interface InputParamsUpdatedBroadcast extends BroadcastEventBase {
  type: 'input-params:updated'
  payload: {
    inputParameters: Record<string, unknown>
  }
}

export interface WorkflowMetadataUpdatedBroadcast extends BroadcastEventBase {
  type: 'workflow:metadata-updated'
  payload: {
    name?: string
    description?: string
    version?: string
    tags?: string[]
  }
}

export type BroadcastEvent =
  | NodeAddedBroadcast
  | NodeDeletedBroadcast
  | NodeUpdatedBroadcast
  | NodeMovedBroadcast
  | NodesMovedBroadcast
  | NodeDuplicatedBroadcast
  | EdgeConnectedBroadcast
  | EdgeDisconnectedBroadcast
  | InputParamsUpdatedBroadcast
  | WorkflowMetadataUpdatedBroadcast

// ============= Workflow List (Organization-wide) =============

export interface WorkflowListItem {
  id: string
  name: string
  description: string | null
  category: string | null
  status: 'active' | 'archived' | 'draft'
  visibility: 'organization' | 'private' | 'public'
  tags: string[]
  version: string
  creator_id: string
  input: Record<string, unknown>
  live_deployment_id: string | null
  created_at: string
  updated_at: string
}

export interface WorkflowsListEvent {
  workflows: WorkflowListItem[]
  total: number
}

// ============= Pending Operations (for optimistic updates) =============

export interface PendingOperation {
  id: string
  type: string
  payload: Record<string, unknown>
  timestamp: number
  status: 'pending' | 'acknowledged' | 'conflicted' | 'failed'
}
