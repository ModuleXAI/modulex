/**
 * Redis Pub/Sub channel names.
 * Must match Python backend channels for cross-service communication.
 */
export const CHANNELS = {
  // Workflow collaboration (internal to Node.js, multi-instance sync)
  workflowCollab: (orgId: string, workflowId: string) =>
    `workflow:collab:org_${orgId}:workflow_${workflowId}`,

  // Python -> Node.js: Workflow updated via REST API
  workflowUpdated: 'workflow:updated',

  // Python -> Node.js: Workflow deleted
  workflowDeleted: 'workflow:deleted',

  // Node.js -> Python: Request workflow data (optional)
  workflowRequest: 'workflow:request',
};

/**
 * Redis key prefixes for caching and state.
 */
export const KEYS = {
  // Organization membership cache
  orgMembership: (orgId: string, userId: string) =>
    `org_member:${orgId}:${userId}`,

  // Rate limiting
  rateLimit: (userId: string) => `ws_rl:${userId}`,

  // User session (for multi-instance)
  userSession: (userId: string) => `ws_session:${userId}`,

  // ============ Presence Keys ============
  // Organization connected users (Set)
  orgUsers: (orgId: string) => `presence:org:${orgId}:users`,

  // Room members (Set)
  roomUsers: (workflowId: string) => `presence:room:${workflowId}:users`,

  // User data (Hash)
  userData: (orgId: string, userId: string) => `presence:org:${orgId}:user:${userId}`,

  // User heartbeat (String with TTL)
  userHeartbeat: (userId: string) => `presence:heartbeat:${userId}`,

  // User's current room
  userRoom: (userId: string) => `presence:user:${userId}:room`,

  // ============ Lock Keys ============
  // Node lock (String with TTL)
  nodeLock: (workflowId: string, nodeId: string) =>
    `lock:workflow:${workflowId}:node:${nodeId}`,

  // Room locks summary (Hash: nodeId -> userId)
  roomLocks: (workflowId: string) => `lock:workflow:${workflowId}:nodes`,

  // ============ Room State Keys ============
  // Room metadata (Hash)
  roomMeta: (workflowId: string) => `room:${workflowId}:meta`,

  // Room version
  roomVersion: (workflowId: string) => `room:${workflowId}:version`,
};
