import { redis } from '../lib/redis.js';
import { KEYS } from '../utils/channels.js';
import { logger } from '../utils/logger.js';

const HEARTBEAT_TTL = 30; // seconds
const HEARTBEAT_INTERVAL = 10000; // 10 seconds

export interface UserPresenceData {
  userId: string;
  userName: string;
  email: string;
  color: string;
  organizationId: string;
  currentWorkflowId: string | null;
  cursorNodeId: string | null;
  socketId: string;
  isIdle: boolean;
  connectedAt: string;
  lastActivity: string;
}

export interface RoomUser {
  userId: string;
  userName: string;
  email: string;
  color: string;
  currentWorkflowId: string | null;
  cursor: { nodeId: string } | null;
  lockedNodeId: string | null;
  isIdle: boolean;
  connectedAt: string;
  lastActivity: string;
}

class RedisPresenceService {
  private static instance: RedisPresenceService;
  private heartbeatTimers: Map<string, NodeJS.Timeout> = new Map();

  static getInstance(): RedisPresenceService {
    if (!RedisPresenceService.instance) {
      RedisPresenceService.instance = new RedisPresenceService();
    }
    return RedisPresenceService.instance;
  }

  // ============ User Connection ============

  /**
   * Register user connection to organization
   * Called when socket connects and authenticates
   */
  async userConnected(data: {
    userId: string;
    userName: string;
    email: string;
    color: string;
    organizationId: string;
    socketId: string;
  }): Promise<void> {
    const { userId, userName, email, color, organizationId, socketId } = data;
    const now = new Date().toISOString();

    const userData: UserPresenceData = {
      userId,
      userName,
      email,
      color,
      organizationId,
      currentWorkflowId: null,
      cursorNodeId: null,
      socketId,
      isIdle: false,
      connectedAt: now,
      lastActivity: now,
    };

    // Use pipeline for atomic operations
    const pipeline = redis.client.pipeline();

    // Add user to organization's connected users set
    pipeline.sadd(KEYS.orgUsers(organizationId), userId);

    // Store user data as hash (flatten object for Redis)
    const flatData: Record<string, string> = {
      userId: userData.userId,
      userName: userData.userName,
      email: userData.email,
      color: userData.color,
      organizationId: userData.organizationId,
      currentWorkflowId: userData.currentWorkflowId || '',
      cursorNodeId: userData.cursorNodeId || '',
      socketId: userData.socketId,
      isIdle: 'false',
      connectedAt: userData.connectedAt,
      lastActivity: userData.lastActivity,
    };
    pipeline.hset(KEYS.userData(organizationId, userId), flatData);

    // Set heartbeat with TTL
    pipeline.setex(KEYS.userHeartbeat(userId), HEARTBEAT_TTL, socketId);

    await pipeline.exec();

    // Start heartbeat timer
    this.startHeartbeat(userId, socketId);

    logger.debug({
      userId,
      organizationId,
      socketId,
    }, 'User presence registered');
  }

  /**
   * Remove user connection
   * Called when socket disconnects
   */
  async userDisconnected(userId: string, organizationId: string): Promise<{
    workflowId: string | null;
    releasedLocks: string[];
  }> {
    // Stop heartbeat
    this.stopHeartbeat(userId);

    // Get current room before cleanup
    const currentRoom = await redis.client.get(KEYS.userRoom(userId));

    // Get user data to find any locks
    let releasedLocks: string[] = [];
    if (currentRoom) {
      releasedLocks = await this.releaseUserLocks(currentRoom, userId);
      await this.leaveRoom(userId, organizationId, currentRoom);
    }

    // Use pipeline for cleanup
    const pipeline = redis.client.pipeline();

    // Remove from organization users
    pipeline.srem(KEYS.orgUsers(organizationId), userId);

    // Delete user data
    pipeline.del(KEYS.userData(organizationId, userId));

    // Delete heartbeat
    pipeline.del(KEYS.userHeartbeat(userId));

    // Delete user room tracking
    pipeline.del(KEYS.userRoom(userId));

    await pipeline.exec();

    logger.debug({
      userId,
      organizationId,
      workflowId: currentRoom,
      releasedLocks,
    }, 'User presence removed');

    return {
      workflowId: currentRoom,
      releasedLocks,
    };
  }

  // ============ Room Management ============

  /**
   * User joins a workflow room
   */
  async joinRoom(
    userId: string,
    organizationId: string,
    workflowId: string
  ): Promise<void> {
    // Check if user is in another room first
    const currentRoom = await redis.client.get(KEYS.userRoom(userId));
    if (currentRoom && currentRoom !== workflowId) {
      await this.leaveRoom(userId, organizationId, currentRoom);
    }

    const pipeline = redis.client.pipeline();

    // Add user to room members
    pipeline.sadd(KEYS.roomUsers(workflowId), userId);

    // Update user's current room
    pipeline.set(KEYS.userRoom(userId), workflowId);

    // Update user data with current workflow
    pipeline.hset(
      KEYS.userData(organizationId, userId),
      'currentWorkflowId',
      workflowId,
      'lastActivity',
      new Date().toISOString()
    );

    await pipeline.exec();

    logger.debug({ userId, workflowId }, 'User joined room');
  }

  /**
   * User leaves a workflow room
   */
  async leaveRoom(
    userId: string,
    organizationId: string,
    workflowId: string
  ): Promise<string[]> {
    // Release any locks the user holds in this room
    const releasedLocks = await this.releaseUserLocks(workflowId, userId);

    const pipeline = redis.client.pipeline();

    // Remove user from room members
    pipeline.srem(KEYS.roomUsers(workflowId), userId);

    // Clear user's current room
    pipeline.del(KEYS.userRoom(userId));

    // Update user data
    pipeline.hset(
      KEYS.userData(organizationId, userId),
      'currentWorkflowId',
      '',
      'cursorNodeId',
      '',
      'lastActivity',
      new Date().toISOString()
    );

    await pipeline.exec();

    logger.debug({ userId, workflowId, releasedLocks }, 'User left room');

    return releasedLocks;
  }

  // ============ Cursor Updates ============

  /**
   * Update user's cursor position
   */
  async updateCursor(
    userId: string,
    organizationId: string,
    nodeId: string | null
  ): Promise<void> {
    await redis.client.hset(
      KEYS.userData(organizationId, userId),
      'cursorNodeId',
      nodeId || '',
      'lastActivity',
      new Date().toISOString()
    );
  }

  // ============ Idle State ============

  /**
   * Set user's idle state
   * Called when user becomes idle (tab hidden, inactivity) or active again
   */
  async setIdleState(
    userId: string,
    organizationId: string,
    isIdle: boolean
  ): Promise<void> {
    await redis.client.hset(
      KEYS.userData(organizationId, userId),
      'isIdle',
      isIdle ? 'true' : 'false',
      'lastActivity',
      new Date().toISOString()
    );

    logger.debug({ userId, isIdle }, 'User idle state changed');
  }

  /**
   * Get user's idle state
   */
  async getIdleState(userId: string, organizationId: string): Promise<boolean> {
    const isIdle = await redis.client.hget(
      KEYS.userData(organizationId, userId),
      'isIdle'
    );
    return isIdle === 'true';
  }

  // ============ Lock Management ============

  /**
   * Acquire a lock on a node
   * Returns success status and lock holder info if denied
   */
  async acquireLock(
    workflowId: string,
    nodeId: string,
    userId: string,
    userName: string
  ): Promise<{
    success: boolean;
    lockedBy?: string;
    lockedByName?: string;
  }> {
    const lockKey = KEYS.nodeLock(workflowId, nodeId);

    // Try to set lock with NX (only if not exists)
    const result = await redis.client.set(
      lockKey,
      JSON.stringify({ userId, userName, lockedAt: Date.now() }),
      'EX',
      300, // 5 minute expiry
      'NX'
    );

    if (result === 'OK') {
      // Also update the room locks hash
      await redis.client.hset(KEYS.roomLocks(workflowId), nodeId, userId);

      logger.debug({ workflowId, nodeId, userId }, 'Lock acquired');
      return { success: true };
    }

    // Lock exists, get holder info
    const existing = await redis.client.get(lockKey);
    if (existing) {
      const holder = JSON.parse(existing);

      // Check if it's the same user (allow re-lock)
      if (holder.userId === userId) {
        // Refresh the lock
        await redis.client.expire(lockKey, 300);
        return { success: true };
      }

      return {
        success: false,
        lockedBy: holder.userId,
        lockedByName: holder.userName,
      };
    }

    // Lock expired between check, try again
    return this.acquireLock(workflowId, nodeId, userId, userName);
  }

  /**
   * Release a lock on a node
   */
  async releaseLock(
    workflowId: string,
    nodeId: string,
    userId: string
  ): Promise<boolean> {
    const lockKey = KEYS.nodeLock(workflowId, nodeId);

    // Verify owner before releasing
    const existing = await redis.client.get(lockKey);
    if (!existing) {
      return true; // Already released
    }

    const holder = JSON.parse(existing);
    if (holder.userId !== userId) {
      return false; // Not the owner
    }

    const pipeline = redis.client.pipeline();
    pipeline.del(lockKey);
    pipeline.hdel(KEYS.roomLocks(workflowId), nodeId);
    await pipeline.exec();

    logger.debug({ workflowId, nodeId, userId }, 'Lock released');
    return true;
  }

  /**
   * Release all locks held by a user in a room
   */
  private async releaseUserLocks(workflowId: string, userId: string): Promise<string[]> {
    const locks = await redis.client.hgetall(KEYS.roomLocks(workflowId));
    const releasedLocks: string[] = [];

    for (const [nodeId, lockHolder] of Object.entries(locks)) {
      if (lockHolder === userId) {
        await this.releaseLock(workflowId, nodeId, userId);
        releasedLocks.push(nodeId);
      }
    }

    return releasedLocks;
  }

  /**
   * Get all locks for a room
   */
  async getRoomLocks(workflowId: string): Promise<Record<string, string>> {
    return await redis.client.hgetall(KEYS.roomLocks(workflowId));
  }

  // ============ Query Methods ============

  /**
   * Get all users in an organization
   */
  async getOrgUsers(organizationId: string): Promise<RoomUser[]> {
    const userIds = await redis.client.smembers(KEYS.orgUsers(organizationId));

    if (userIds.length === 0) {
      return [];
    }

    const pipeline = redis.client.pipeline();
    for (const userId of userIds) {
      pipeline.hgetall(KEYS.userData(organizationId, userId));
    }

    const results = await pipeline.exec();
    if (!results) return [];

    return results
      .map(([err, data]) => {
        if (err || !data || Object.keys(data).length === 0) return null;
        const userData = data as Record<string, string>;
        const cursorNodeId = userData.cursorNodeId || null;
        return {
          userId: userData.userId,
          userName: userData.userName,
          email: userData.email,
          color: userData.color,
          currentWorkflowId: userData.currentWorkflowId || null,
          cursor: cursorNodeId ? { nodeId: cursorNodeId } : null,
          lockedNodeId: userData.lockedNodeId || null,
          isIdle: userData.isIdle === 'true',
          connectedAt: userData.connectedAt,
          lastActivity: userData.lastActivity,
        };
      })
      .filter((u): u is RoomUser => u !== null);
  }

  /**
   * Get all users in a room
   */
  async getRoomUsers(workflowId: string, organizationId: string): Promise<RoomUser[]> {
    const userIds = await redis.client.smembers(KEYS.roomUsers(workflowId));

    if (userIds.length === 0) {
      return [];
    }

    // Get locks for this room (nodeId -> userId mapping)
    // Flip to userId -> nodeId for easy lookup
    const locks = await this.getRoomLocks(workflowId);
    const userLocks = new Map<string, string>();
    for (const [nodeId, lockUserId] of Object.entries(locks)) {
      userLocks.set(lockUserId, nodeId);
    }

    const pipeline = redis.client.pipeline();
    for (const userId of userIds) {
      pipeline.hgetall(KEYS.userData(organizationId, userId));
    }

    const results = await pipeline.exec();
    if (!results) return [];

    return results
      .map(([err, data]) => {
        if (err || !data || Object.keys(data).length === 0) return null;
        const userData = data as Record<string, string>;
        const cursorNodeId = userData.cursorNodeId || null;
        return {
          userId: userData.userId,
          userName: userData.userName,
          email: userData.email,
          color: userData.color,
          currentWorkflowId: userData.currentWorkflowId || null,
          cursor: cursorNodeId ? { nodeId: cursorNodeId } : null,
          lockedNodeId: userLocks.get(userData.userId) || null,
          isIdle: userData.isIdle === 'true',
          connectedAt: userData.connectedAt,
          lastActivity: userData.lastActivity,
        };
      })
      .filter((u): u is RoomUser => u !== null);
  }

  /**
   * Get room member count
   */
  async getRoomUserCount(workflowId: string): Promise<number> {
    return await redis.client.scard(KEYS.roomUsers(workflowId));
  }

  /**
   * Check if room has any members
   */
  async isRoomEmpty(workflowId: string): Promise<boolean> {
    const count = await this.getRoomUserCount(workflowId);
    return count === 0;
  }

  // ============ Heartbeat ============

  private startHeartbeat(userId: string, socketId: string): void {
    // Clear existing timer if any
    this.stopHeartbeat(userId);

    const timer = setInterval(async () => {
      try {
        // Refresh heartbeat TTL
        await redis.client.setex(KEYS.userHeartbeat(userId), HEARTBEAT_TTL, socketId);
      } catch (err) {
        logger.error({ err, userId }, 'Heartbeat update failed');
      }
    }, HEARTBEAT_INTERVAL);

    this.heartbeatTimers.set(userId, timer);
  }

  private stopHeartbeat(userId: string): void {
    const timer = this.heartbeatTimers.get(userId);
    if (timer) {
      clearInterval(timer);
      this.heartbeatTimers.delete(userId);
    }
  }

  /**
   * Clean up stale presence data (run periodically)
   */
  async cleanupStalePresence(): Promise<void> {
    // This would scan for users without valid heartbeats
    // and clean up their presence data
    // Implementation depends on specific requirements
    logger.debug('Stale presence cleanup triggered');
  }

  // ============ Shutdown ============

  async shutdown(): Promise<void> {
    // Stop all heartbeat timers
    for (const timer of this.heartbeatTimers.values()) {
      clearInterval(timer);
    }
    this.heartbeatTimers.clear();

    logger.info('Presence service shutdown complete');
  }
}

export const presenceService = RedisPresenceService.getInstance();
