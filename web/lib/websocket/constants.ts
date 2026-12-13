/**
 * WebSocket Constants for Workflow Collaboration
 */

// ============= Socket Configuration =============

export const SOCKET_CONFIG = {
  /** Maximum reconnection attempts before giving up */
  RECONNECT_ATTEMPTS: 5,

  /** Base delay between reconnection attempts (ms) */
  RECONNECT_BASE_DELAY: 1000,

  /** Maximum delay between reconnection attempts (ms) */
  RECONNECT_MAX_DELAY: 30000,

  /** Timeout for operations waiting for ack (ms) */
  OPERATION_TIMEOUT: 10000,

  /** Debounce delay for cursor updates (ms) */
  CURSOR_DEBOUNCE: 150,

  /** Auto-release lock after inactivity (ms) - handled by server */
  LOCK_TIMEOUT: 60000,

  /** Ping interval to keep connection alive (ms) */
  PING_INTERVAL: 25000,

  /** Timeout waiting for 'joined' response after emitting join-workflow (ms) */
  JOIN_TIMEOUT: 3500,

  /** Maximum retries for join-workflow if 'joined' response not received */
  JOIN_MAX_RETRIES: 3,
} as const

// ============= Emit Event Names =============

export const EMIT_EVENTS = {
  // Workflow room
  JOIN_WORKFLOW: 'join-workflow',
  LEAVE_WORKFLOW: 'leave-workflow',

  // Node operations
  NODE_ADD: 'node:add',
  NODE_DELETE: 'node:delete',
  NODES_DELETE: 'nodes:delete',
  NODE_UPDATE: 'node:update',
  NODE_MOVE: 'node:move',
  NODES_MOVE: 'nodes:move',
  NODE_DUPLICATE: 'node:duplicate',
  NODE_TOGGLE_ENABLED: 'node:toggle-enabled',

  // Edge operations
  EDGE_CONNECT: 'edge:connect',
  EDGE_DISCONNECT: 'edge:disconnect',

  // Workflow operations
  INPUT_PARAMS_UPDATE: 'input-params:update',
  WORKFLOW_METADATA_UPDATE: 'workflow:metadata-update',
  WORKFLOW_CREATE: 'workflow:create',
  WORKFLOW_DELETE: 'workflow:delete',
  REQUEST_WORKFLOWS_LIST: 'request-workflows-list',

  // Batch
  BATCH: 'batch',

  // External sync (from Composer)
  WORKFLOW_EXTERNAL_SYNC: 'workflow:external-sync',

  // Presence / Cursor
  CURSOR: 'cursor',
  CURSOR_MOVE: 'cursor:move',

  // Locking
  LOCK: 'lock',
  UNLOCK: 'unlock',

  // User Idle
  USER_IDLE: 'user:idle',
  USER_ACTIVE: 'user:active',
} as const

// ============= Listen Event Names =============

export const LISTEN_EVENTS = {
  // Connection
  CONNECTED: 'connected',
  CONNECT: 'connect',
  DISCONNECT: 'disconnect',
  CONNECT_ERROR: 'connect_error',

  // Workflow room
  JOINED: 'joined',
  LEFT: 'left',

  // Acknowledgments
  ACK: 'ack',
  CONFLICT: 'conflict',
  ERROR: 'error',

  // Presence / Cursor
  PRESENCE: 'presence',
  CURSOR_MOVED: 'cursor_moved',

  // Locking
  LOCK_ACK: 'lock_ack',
  LOCK_DENIED: 'lock_denied',
  LOCK_ACQUIRED: 'lock_acquired',
  LOCK_RELEASED: 'lock_released',
  UNLOCK_ACK: 'unlock_ack',
  LOCKS_RELEASED: 'locks_released',

  // Persistence
  SAVED: 'saved',

  // External updates
  WORKFLOW_UPDATED_EXTERNALLY: 'workflow_updated_externally',
  WORKFLOW_EXTERNAL_UPDATED: 'workflow:external-updated',

  // Workflow CRUD (global events)
  WORKFLOW_CREATED: 'workflow:created',
  WORKFLOW_DELETED: 'workflow:deleted',

  // Workflow List (organization-wide)
  WORKFLOWS_LIST: 'workflows_list',

  // User Idle
  USER_IDLE_CHANGED: 'user_idle_changed',

  // Broadcast events (from other users)
  NODE_ADDED: 'node:added',
  NODE_DELETED: 'node:deleted',
  NODE_UPDATED: 'node:updated',
  NODE_MOVED: 'node:moved',
  NODES_MOVED: 'nodes:moved',
  NODE_DUPLICATED: 'node:duplicated',
  EDGE_CONNECTED: 'edge:connected',
  EDGE_DISCONNECTED: 'edge:disconnected',
  INPUT_PARAMS_UPDATED: 'input-params:updated',
  WORKFLOW_METADATA_UPDATED: 'workflow:metadata-updated',
} as const

// ============= Error Codes =============

export const ERROR_CODES = {
  PERMISSION_DENIED: 'permission_denied',
  NOT_IN_WORKFLOW: 'not_in_workflow',
  ROOM_NOT_FOUND: 'room_not_found',
  NODE_NOT_FOUND: 'node_not_found',
  EDGE_NOT_FOUND: 'edge_not_found',
  WORKFLOW_NOT_FOUND: 'workflow_not_found',
  ACCESS_DENIED: 'access_denied',
  WORKFLOW_DELETED: 'workflow_deleted',
  CREATE_FAILED: 'create_failed',
  DELETE_FAILED: 'delete_failed',
  PATCH_FAILED: 'patch_failed',
  RATE_LIMITED: 'rate_limited',
  WORKFLOWS_LIST_FAILED: 'workflows_list_failed',
} as const

// ============= User Colors =============

/** Predefined colors for user presence indicators */
export const USER_COLORS = [
  '#FF6B6B', // Red
  '#4ECDC4', // Teal
  '#45B7D1', // Blue
  '#96CEB4', // Green
  '#FFEAA7', // Yellow
  '#DDA0DD', // Plum
  '#98D8C8', // Mint
  '#F7DC6F', // Gold
  '#BB8FCE', // Purple
  '#85C1E9', // Sky Blue
] as const

/**
 * Get a consistent color for a user based on their ID
 */
export function getUserColor(userId: string): string {
  let hash = 0
  for (let i = 0; i < userId.length; i++) {
    const char = userId.charCodeAt(i)
    hash = (hash << 5) - hash + char
    hash = hash & hash // Convert to 32bit integer
  }
  return USER_COLORS[Math.abs(hash) % USER_COLORS.length]
}
