import type { Server, Socket } from '../types/socket.js';
import { WorkflowRoom } from './workflowRoom.js';
import { getWorkflowEditVersion } from '../services/workflowService.js';
import { logger } from '../utils/logger.js';

class RoomManager {
  private static instance: RoomManager;
  private rooms: Map<string, WorkflowRoom> = new Map();
  private io: Server | null = null;

  static getInstance(): RoomManager {
    if (!RoomManager.instance) {
      RoomManager.instance = new RoomManager();
    }
    return RoomManager.instance;
  }

  initialize(io: Server): void {
    this.io = io;
  }

  async getOrCreateRoom(
    workflowId: string,
    organizationId: string
  ): Promise<WorkflowRoom> {
    let room = this.rooms.get(workflowId);

    if (!room) {
      const version = await getWorkflowEditVersion(workflowId);
      room = new WorkflowRoom(this.io!, workflowId, organizationId, version);
      this.rooms.set(workflowId, room);
      logger.info({ workflowId }, 'Created new room');
    }

    return room;
  }

  getRoom(workflowId: string): WorkflowRoom | undefined {
    return this.rooms.get(workflowId);
  }

  async removeRoom(workflowId: string): Promise<void> {
    const room = this.rooms.get(workflowId);
    if (room) {
      await room.destroy();
      this.rooms.delete(workflowId);
    }
  }

  async handleUserLeave(socket: Socket): Promise<void> {
    const workflowId = socket.data.currentWorkflowId;
    if (!workflowId) return;

    const room = this.rooms.get(workflowId);
    if (!room) return;

    const releasedLocks = room.removeUser(socket.data.userId);
    socket.leave(room.roomName);
    socket.data.currentWorkflowId = null;

    // Broadcast lock releases
    if (releasedLocks.length > 0) {
      this.io!.to(room.roomName).emit('locks_released', {
        workflowId,
        nodeIds: releasedLocks,
        userId: socket.data.userId,
      });
    }

    // Destroy room if empty
    if (room.userCount === 0) {
      await this.removeRoom(workflowId);
    }
  }

  getRoomCount(): number {
    return this.rooms.size;
  }

  /**
   * Get all active rooms (for admin dashboard)
   */
  getAllRooms(): Map<string, WorkflowRoom> {
    return this.rooms;
  }

  getConnectedUsers(organizationId: string): Array<{
    userId: string;
    userName: string;
    email: string;
    color: string;
    currentWorkflowId: string | null;
    connectedAt: string;
  }> {
    // This would need socket tracking - simplified version
    // In real implementation, maintain a Map of connected users
    return [];
  }

  async shutdown(): Promise<void> {
    for (const room of this.rooms.values()) {
      await room.destroy();
    }
    this.rooms.clear();
  }
}

export const roomManager = RoomManager.getInstance();
