import type { Server, Socket } from '../types/socket.js';
import { presenceService } from '../services/redisPresenceService.js';
import { roomManager } from '../rooms/manager.js';
import { logger } from './logger.js';

const IDLE_TIMEOUT_MS = 5 * 60 * 1000; // 5 minutes of inactivity
const CHECK_INTERVAL_MS = 60 * 1000;   // Check every minute

/**
 * Server-side idle tracker for fallback detection
 * Automatically marks users as idle if no activity for IDLE_TIMEOUT_MS
 * This is a fallback for cases where frontend doesn't send idle events
 */
class IdleTracker {
  private lastActivity: Map<string, number> = new Map();
  private checkTimer: NodeJS.Timeout | null = null;
  private io: Server | null = null;

  /**
   * Initialize with Socket.io server reference
   */
  initialize(io: Server): void {
    this.io = io;
    this.startChecking();
  }

  /**
   * Record user activity (call on any meaningful event)
   */
  recordActivity(userId: string): void {
    this.lastActivity.set(userId, Date.now());
  }

  /**
   * Remove user from tracking (call on disconnect)
   */
  remove(userId: string): void {
    this.lastActivity.delete(userId);
  }

  /**
   * Start periodic idle check
   */
  private startChecking(): void {
    if (this.checkTimer) return;

    this.checkTimer = setInterval(() => {
      this.checkIdleUsers();
    }, CHECK_INTERVAL_MS);

    // Don't prevent process exit
    this.checkTimer.unref();
  }

  /**
   * Check for idle users and mark them
   */
  private async checkIdleUsers(): Promise<void> {
    if (!this.io) return;

    const now = Date.now();
    const idleThreshold = now - IDLE_TIMEOUT_MS;

    for (const [userId, lastTime] of this.lastActivity) {
      if (lastTime < idleThreshold) {
        await this.markUserIdle(userId);
      }
    }
  }

  /**
   * Mark a specific user as idle (server-initiated)
   */
  private async markUserIdle(userId: string): Promise<void> {
    if (!this.io) return;

    // Find the user's socket
    const sockets = await this.io.fetchSockets();
    const userSocket = sockets.find(s => s.data.userId === userId);

    if (!userSocket || userSocket.data.isIdle) {
      // Already idle or disconnected
      return;
    }

    // Mark as idle
    userSocket.data.isIdle = true;

    // Update Redis
    await presenceService.setIdleState(
      userId,
      userSocket.data.organizationId,
      true
    );

    // Broadcast to workflow room
    const workflowId = userSocket.data.currentWorkflowId;
    if (workflowId) {
      const room = roomManager.getRoom(workflowId);
      if (room) {
        room.broadcast('user_idle_changed', {
          userId,
          userName: userSocket.data.userName,
          isIdle: true,
          workflowId,
        });
      }
    }

    logger.info({ userId }, 'User marked idle by server (timeout)');
  }

  /**
   * Graceful shutdown
   */
  shutdown(): void {
    if (this.checkTimer) {
      clearInterval(this.checkTimer);
      this.checkTimer = null;
    }
    this.lastActivity.clear();
    this.io = null;
  }

  /**
   * Get tracked user count (for monitoring)
   */
  get size(): number {
    return this.lastActivity.size;
  }
}

export const idleTracker = new IdleTracker();
