import type { Socket as BaseSocket, Server as BaseServer } from 'socket.io';

// ============ SOCKET DATA ============

export interface SocketData {
  userId: string;        // Internal DB user ID
  email: string;
  userName: string;
  organizationId: string;
  organizationRole: 'owner' | 'admin' | 'member';
  color: string;
  currentWorkflowId: string | null;
  isIdle: boolean;       // User idle state (tab hidden or inactive)
}

export type Socket = BaseSocket<
  ClientToServerEvents,
  ServerToClientEvents,
  Record<string, never>,
  SocketData
>;

export type Server = BaseServer<
  ClientToServerEvents,
  ServerToClientEvents,
  Record<string, never>,
  SocketData
>;

// ============ NODE TYPES ============

export type NodeType =
  | 'llm' | 'agent' | 'tool' | 'function' | 'transformer'
  // Routing types. Split out of the single `conditional` type: the node's `type`
  // now carries what `conditional_config.condition_type` used to.
  //   if_else    <- condition_type: 'expression'   (config.if_else_config)
  //   llm_router <- condition_type: 'llm'          (config.llm_router_config)
  //   loop       <- condition_type: 'loop'         (config.loop_config, one level
  //                                                 shallower than the legacy nesting)
  | 'if_else' | 'llm_router' | 'loop'
  | 'interrupt' | 'guardrails' | 'knowledge' | 'files'
  // Non-executing and contract types. `note` never runs; `response` declares what the workflow
  // returns and ends the run.
  | 'note' | 'response'
  // Added with the node-type batch. `workflow` runs another workflow as a step, so its config key
  // is `sub_workflow_config` and NOT `workflow_config` — the one entry here that does not follow
  // the pattern, because `workflow_config` would read as the whole document's config.
  | 'evaluator' | 'wait' | 'memory' | 'workflow'
  // Triggers — where a run BEGINS. The `_trigger` suffix is what keeps the inbound `api_trigger`
  // from colliding with an outbound API call while meaning the opposite direction.
  | 'manual_trigger' | 'schedule_trigger' | 'webhook_trigger' | 'api_trigger'
  // DEPRECATED: pre-split combined type. Still accepted so stored graphs and old
  // clients keep working; removed once the backend data migration reports zero rows.
  | 'conditional';

export interface NodeSchema {
  id: string;
  type: NodeType;
  name: string;
  description: string;
  enabled: boolean;
  x: number;
  y: number;
  parent_id?: string | null;
  port_orientation?: 'horizontal' | 'vertical';
  render_height?: number | null;
  config: Record<string, unknown>;
}

export interface EdgeSchema {
  source: string;
  target: string;
  sourceHandle?: string;
  targetHandle?: string;
}

// ============ CLIENT -> SERVER EVENTS ============

export interface ClientToServerEvents {
  // Connection management
  'join-workflow': (data: { workflowId: string }) => void;
  'leave-workflow': () => void;

  // Node events
  'node:add': (data: NodeAddEvent) => void;
  'node:delete': (data: NodeDeleteEvent) => void;
  'node:update': (data: NodeUpdateEvent) => void;
  'node:move': (data: NodeMoveEvent) => void;
  'nodes:move': (data: NodesMoveEvent) => void;
  'node:duplicate': (data: NodeDuplicateEvent) => void;
  'node:toggle-enabled': (data: NodeToggleEnabledEvent) => void;

  // Edge events
  'edge:connect': (data: EdgeConnectEvent) => void;
  'edge:disconnect': (data: EdgeDisconnectEvent) => void;

  // Workflow events
  'workflow:create': (data: WorkflowCreateEvent) => void;
  'workflow:delete': (data: WorkflowDeleteEvent) => void;
  'input-params:update': (data: InputParamsUpdateEvent) => void;
  'workflow:metadata-update': (data: WorkflowMetadataUpdateEvent) => void;

  // Batch operation
  'batch': (data: BatchOperationEvent) => void;

  // Legacy patch (for backwards compatibility)
  'patch': (data: { version: number; patches: unknown[] }) => void;

  // Presence
  'cursor': (data: { nodeId: string | null }) => void;
  'cursor:move': (data: CursorMoveEvent) => void;
  'lock': (data: { nodeId: string }) => void;
  'unlock': (data: { nodeId: string }) => void;

  // Idle state
  'user:idle': () => void;
  'user:active': () => void;

  // Status
  'get-status': () => void;
  'get-org-users': () => void;

  // Workflows list request
  'request-workflows-list': () => void;

  // External sync (from composer or other external sources)
  'workflow:external-sync': (data: WorkflowExternalSyncEvent) => void;
}

// ============ CURSOR EVENT PAYLOADS ============

export interface CursorMoveEvent {
  x: number;
  y: number;
  nodeId?: string | null;  // Optional: which node is being hovered
}

// ============ NODE EVENT PAYLOADS ============

export interface NodeAddEvent {
  type: 'node:add';
  version: number;
  payload: {
    node: NodeSchema;
  };
}

export interface NodeDeleteEvent {
  type: 'node:delete';
  version: number;
  payload: {
    nodeId: string;
  };
}

export interface NodeUpdateEvent {
  type: 'node:update';
  version: number;
  payload: {
    nodeId: string;
    updates: {
      name?: string;
      description?: string;
      enabled?: boolean;
      parent_id?: string | null;
      port_orientation?: 'horizontal' | 'vertical';
      render_height?: number | null;
      x?: number;
      y?: number;
      config?: Record<string, unknown>;
    };
  };
}

export interface NodeMoveEvent {
  type: 'node:move';
  version: number;
  payload: {
    nodeId: string;
    position: { x: number; y: number };
  };
}

export interface NodesMoveEvent {
  type: 'nodes:move';
  version: number;
  payload: {
    moves: Array<{
      nodeId: string;
      position: { x: number; y: number };
    }>;
  };
}

export interface NodeDuplicateEvent {
  type: 'node:duplicate';
  version: number;
  payload: {
    sourceNodeId: string;
    newNode: {
      id: string;
      name: string;
      x: number;
      y: number;
    };
  };
}

export interface NodeToggleEnabledEvent {
  type: 'node:toggle-enabled';
  version: number;
  payload: {
    nodeId: string;
    enabled: boolean;
  };
}

// ============ EDGE EVENT PAYLOADS ============

/**
 * Routing metadata the canvas attaches to edge events.
 *
 * DELIBERATELY IGNORED. `workflow-canvas.tsx` sends this on every
 * `edge:connect`/`edge:disconnect`, and it has always been dropped here: the
 * stored edge is a plain `{source, target, sourceHandle}` and routing lives in
 * the source node's config, which is what the backend reads. It is declared
 * only so the drift is visible in the type instead of being discovered by
 * accident. Do not start honouring it without reconciling with the REST save
 * path, which writes a different, aggregated edge shape for the same node.
 */
export type EdgeConditionPayload = Record<string, unknown>;

export interface EdgeConnectEvent {
  type: 'edge:connect';
  version: number;
  payload: {
    source: string;
    target: string;
    sourceHandle?: string;
    targetHandle?: string;
    /** Accepted and discarded — see EdgeConditionPayload. */
    condition?: EdgeConditionPayload;
  };
}

export interface EdgeDisconnectEvent {
  type: 'edge:disconnect';
  version: number;
  payload: {
    source: string;
    target: string;
    sourceHandle?: string;
    targetHandle?: string;
    /** Accepted and discarded — see EdgeConditionPayload. */
    condition?: EdgeConditionPayload;
  };
}

// ============ WORKFLOW EVENT PAYLOADS ============

export interface InputParamsUpdateEvent {
  type: 'input-params:update';
  version: number;
  payload: {
    inputParameters: Record<string, {
      value: unknown;
      type: 'string' | 'integer' | 'number' | 'boolean' | 'array' | 'object';
    }>;
  };
}

export interface WorkflowMetadataUpdateEvent {
  type: 'workflow:metadata-update';
  version: number;
  payload: {
    name?: string;
    description?: string;
    version?: string;
    tags?: string[];
  };
}

export interface WorkflowCreateEvent {
  type: 'workflow:create';
  payload: {
    name?: string;  // Opsiyonel - verilmezse otomatik uretilir
    description?: string;
    tags?: string[];
  };
}

export interface WorkflowDeleteEvent {
  type: 'workflow:delete';
  payload: {
    workflowId: string;
  };
}

export interface WorkflowExternalSyncEvent {
  type: 'workflow:external-sync';
  workflowId: string;
  source: 'composer' | 'api' | 'deployment';
  editVersion: number;
  changesMade?: string[];
  editedBy?: string;
  // Direct workflow data - if provided, skips DB fetch (more performant)
  workflow?: {
    nodes: NodeSchema[];
    edges: EdgeSchema[];
    metadata?: Record<string, unknown>;
    state_schema?: Record<string, unknown>;
    // Optional START-node canvas position, so a composer can reposition
    // __start__ live. Absent payloads fall back to the room's current value.
    start_position?: { x: number; y: number };
  };
  /**
   * Optional default-value bag for runtime input parameters, matching the
   * shape persisted in the workflows.input column. When present (e.g.,
   * emitted by the AI composer after a set_workflow_input_parameters call),
   * it is broadcast to the room so live Start Node forms repopulate
   * without a refresh.
   */
  input?: Record<string, {
    value: unknown;
    type: 'string' | 'integer' | 'number' | 'boolean' | 'array' | 'object';
  }>;
}

// ============ BATCH OPERATION ============

export type WorkflowEvent =
  | NodeAddEvent
  | NodeDeleteEvent
  | NodeUpdateEvent
  | NodeMoveEvent
  | NodesMoveEvent
  | NodeDuplicateEvent
  | NodeToggleEnabledEvent
  | EdgeConnectEvent
  | EdgeDisconnectEvent
  | InputParamsUpdateEvent
  | WorkflowMetadataUpdateEvent;

export interface BatchOperationEvent {
  type: 'batch';
  version: number;
  payload: {
    operations: WorkflowEvent[];
  };
}

// ============ WORKFLOW LIST ============

export interface WorkflowListItem {
  id: string;
  name: string;
  description: string | null;
  category: string | null;
  status: string;
  visibility: string;
  tags: string[];
  version: string;
  creator_id: string | null;
  input: Record<string, unknown>;
  live_deployment_id: string | null;
  created_at: string;
  updated_at: string;
}

export interface WorkflowsListPayload {
  workflows: WorkflowListItem[];
  total: number;
}

// ============ SERVER -> CLIENT EVENTS ============

export interface ServerToClientEvents {
  // Connection
  'connected': (data: ConnectedPayload) => void;
  'joined': (data: JoinedPayload) => void;
  'left': (data: LeftPayload) => void;

  // Workflows list (org-wide)
  'workflows_list': (data: WorkflowsListPayload) => void;

  // Acknowledgments
  'ack': (data: { version: number }) => void;
  'patch_ack': (data: { version: number }) => void;
  'conflict': (data: ConflictPayload) => void;

  // Node broadcasts
  'node:added': (data: NodeAddedBroadcast) => void;
  'node:deleted': (data: NodeDeletedBroadcast) => void;
  'node:updated': (data: NodeUpdatedBroadcast) => void;
  'node:moved': (data: NodeMovedBroadcast) => void;
  'nodes:moved': (data: NodesMovedBroadcast) => void;
  'node:duplicated': (data: NodeDuplicatedBroadcast) => void;

  // Edge broadcasts
  'edge:connected': (data: EdgeConnectedBroadcast) => void;
  'edge:disconnected': (data: EdgeDisconnectedBroadcast) => void;

  // Workflow broadcasts
  'workflow:created': (data: WorkflowCreatedPayload) => void;
  'workflow:deleted': (data: WorkflowDeletedPayload) => void;
  'input-params:updated': (data: InputParamsUpdatedBroadcast) => void;
  'workflow:metadata-updated': (data: WorkflowMetadataUpdatedBroadcast) => void;

  // Legacy patch (for backwards compatibility)
  'patch': (data: PatchPayload) => void;

  // Presence
  'presence': (data: PresencePayload) => void;
  'cursor_moved': (data: CursorMovedBroadcast) => void;
  'lock_acquired': (data: LockPayload) => void;
  'lock_released': (data: LockPayload) => void;
  'lock_ack': (data: { nodeId: string }) => void;
  'lock_denied': (data: LockDeniedPayload) => void;
  'unlock_ack': (data: { nodeId: string }) => void;
  'locks_released': (data: LocksReleasedPayload) => void;
  'user_idle_changed': (data: UserIdleChangedPayload) => void;

  // Persistence
  'saved': (data: SavedPayload) => void;

  // Status
  'error': (data: ErrorPayload) => void;
  'status': (data: StatusPayload) => void;
  'org_users': (data: OrgUsersPayload) => void;
  'workflow:external-updated': (data: WorkflowExternalUpdatedPayload) => void;
}

// ============ BROADCAST PAYLOADS ============

export interface WorkflowCreatedPayload {
  workflowId: string;
  workflow: Record<string, unknown>;
  version: number;
  createdBy: {
    userId: string;
    userName: string;
    email: string;
  };
  createdAt: string;
}

export interface WorkflowExternalUpdatedPayload {
  workflowId: string;
  version: number;
  source: 'composer' | 'api' | 'deployment';
  workflow: Record<string, unknown>;  // Updated workflow schema
  // Forwarded as-is from the sync event when the caller (e.g. AI composer)
  // included it. Undefined means "input unchanged"; an empty object means
  // "explicitly emptied".
  input?: Record<string, {
    value: unknown;
    type: 'string' | 'integer' | 'number' | 'boolean' | 'array' | 'object';
  }>;
  changesMade?: string[];
  editedBy?: {
    userId: string;
    userName?: string;
  };
  timestamp: string;
}

export interface WorkflowDeletedPayload {
  workflowId: string;
  deletedBy: {
    userId: string;
    userName: string;
    email: string;
  };
  deletedAt: string;
}

export interface NodeAddedBroadcast {
  type: 'node:added';
  workflowId: string;
  version: number;
  userId: string;
  userName: string;
  payload: { node: NodeSchema };
}

export interface NodeDeletedBroadcast {
  type: 'node:deleted';
  workflowId: string;
  version: number;
  userId: string;
  userName: string;
  payload: {
    nodeId: string;
    deletedEdges: string[];
  };
}

export interface NodeUpdatedBroadcast {
  type: 'node:updated';
  workflowId: string;
  version: number;
  userId: string;
  userName: string;
  payload: {
    nodeId: string;
    updates: Record<string, unknown>;
  };
}

export interface NodeMovedBroadcast {
  type: 'node:moved';
  workflowId: string;
  version: number;
  userId: string;
  payload: {
    nodeId: string;
    position: { x: number; y: number };
  };
}

export interface NodesMovedBroadcast {
  type: 'nodes:moved';
  workflowId: string;
  version: number;
  userId: string;
  payload: {
    moves: Array<{
      nodeId: string;
      position: { x: number; y: number };
    }>;
  };
}

export interface NodeDuplicatedBroadcast {
  type: 'node:duplicated';
  workflowId: string;
  version: number;
  userId: string;
  userName: string;
  payload: {
    sourceNodeId: string;
    newNode: NodeSchema;
  };
}

export interface EdgeConnectedBroadcast {
  type: 'edge:connected';
  workflowId: string;
  version: number;
  userId: string;
  userName: string;
  payload: { edge: EdgeSchema };
}

export interface EdgeDisconnectedBroadcast {
  type: 'edge:disconnected';
  workflowId: string;
  version: number;
  userId: string;
  payload: {
    source: string;
    target: string;
    sourceHandle?: string;
  };
}

export interface InputParamsUpdatedBroadcast {
  type: 'input-params:updated';
  workflowId: string;
  version: number;
  userId: string;
  userName: string;
  payload: {
    inputParameters: Record<string, unknown>;
  };
}

export interface WorkflowMetadataUpdatedBroadcast {
  type: 'workflow:metadata-updated';
  workflowId: string;
  version: number;
  userId: string;
  userName: string;
  payload: {
    name?: string;
    description?: string;
    version?: string;
    tags?: string[];
  };
}

// ============ CURSOR BROADCAST ============

export interface CursorMovedBroadcast {
  workflowId: string;
  userId: string;
  userName: string;
  color: string;
  x: number;
  y: number;
  nodeId?: string | null;
}

// ============ COMMON PAYLOADS ============

export interface ConnectedPayload {
  userId: string;
  userName: string;
  color: string;
  organizationId: string;
}

export interface JoinedPayload {
  workflowId: string;
  version: number;
  workflow: Record<string, unknown>;  // Inner workflow schema (nodes, edges, etc.)
  input: Record<string, unknown>;     // Input parameters schema
  config: Record<string, unknown>;    // Workflow config
  stream: Record<string, unknown>;    // Stream settings
  liveDeploymentId: string | null;    // Current live deployment ID
  users: UserPresence[];
  nodeLocks: Record<string, string>;
  alreadyJoined?: boolean;
}

export interface LeftPayload {
  workflowId: string | null;
  success: boolean;
}

export interface PatchPayload {
  workflowId: string;
  version: number;
  patches: unknown[];
  userId: string;
  userName: string;
}

export interface ConflictPayload {
  yourVersion: number;
  serverVersion: number;
  resolution: 'rebase';
}

export interface PresencePayload {
  workflowId: string;
  users: UserPresence[];
  nodeLocks: Record<string, string>;
}

export interface LockPayload {
  workflowId: string;
  nodeId: string;
  userId: string;
  userName?: string;
}

export interface LockDeniedPayload {
  nodeId: string;
  lockedBy: string;
  lockedByName: string;
  error: string;
}

export interface LocksReleasedPayload {
  workflowId: string;
  nodeIds: string[];
  userId: string;
}

export interface UserIdleChangedPayload {
  userId: string;
  userName: string;
  isIdle: boolean;
  workflowId?: string;
}

export interface SavedPayload {
  workflowId: string;
  version: number;
  savedAt: string;
  patchesCount: number;
}

export interface ErrorPayload {
  code: string;
  message: string;
  /**
   * Optional transport-level retry hint in milliseconds.
   *
   * Currently emitted only on the `rate_limited` deny from the ws message
   * flood-limiter (see src/middleware/rateLimit.ts), derived from the
   * rejected RateLimiterRes.msBeforeNext. Lets the FE render a countdown
   * comparable to the backend 429 `Retry-After` (billing/usage contract §1).
   *
   * NOTE: This is a generic transport hint, NOT a billing-denial-envelope
   * field. ws is out of scope for run admission / the {layer,key,current,
   * limit,reason} envelope, which transits the Python REST + SSE path, not
   * this socket (see the billing/usage overhaul brief, P2-2). Do not add the
   * billing-envelope fields here unless a run-mirroring decision is made.
   */
  retryAfterMs?: number;
}

export interface StatusPayload {
  connected: boolean;
  organizationId: string;
  currentWorkflowId: string | null;
  cursorNodeId: string | null;
  lockedNodeId: string | null;
  connectedAt: string;
}

export interface OrgUsersPayload {
  users: Array<{
    userId: string;
    userName: string;
    email: string;
    color: string;
    currentWorkflowId: string | null;
    connectedAt: string;
  }>;
}

export interface UserPresence {
  userId: string;
  userName: string;
  email: string;
  color: string;
  cursor: { nodeId: string } | null;
  lockedNodeId: string | null;
  isIdle: boolean;
  connectedAt: string;
  lastActivity: string;
}
