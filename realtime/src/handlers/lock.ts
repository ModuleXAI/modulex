import type { Socket } from '../types/socket.js';
import { roomManager } from '../rooms/manager.js';
import { presenceService } from '../services/redisPresenceService.js';

export async function handleLock(
  socket: Socket,
  data: { nodeId: string }
): Promise<void> {
  const { nodeId } = data;
  const workflowId = socket.data.currentWorkflowId;

  if (!workflowId) {
    socket.emit('error', {
      code: 'not_in_workflow',
      message: 'Must join a workflow first',
    });
    return;
  }

  const room = roomManager.getRoom(workflowId);
  if (!room) {
    socket.emit('error', {
      code: 'room_not_found',
      message: 'Room not found',
    });
    return;
  }

  // Use Redis-based distributed lock
  const result = await presenceService.acquireLock(
    workflowId,
    nodeId,
    socket.data.userId,
    socket.data.userName
  );

  if (result.success) {
    socket.emit('lock_ack', { nodeId });

    // Broadcast to all in room (Redis adapter will sync across instances)
    socket.to(room.roomName).emit('lock_acquired', {
      workflowId,
      nodeId,
      userId: socket.data.userId,
      userName: socket.data.userName,
    });
  } else {
    socket.emit('lock_denied', {
      nodeId,
      lockedBy: result.lockedBy!,
      lockedByName: result.lockedByName!,
      error: 'node_locked',
    });
  }
}

export async function handleUnlock(
  socket: Socket,
  data: { nodeId: string }
): Promise<void> {
  const { nodeId } = data;
  const workflowId = socket.data.currentWorkflowId;

  if (!workflowId) return;

  const room = roomManager.getRoom(workflowId);
  if (!room) return;

  // Use Redis-based distributed lock
  const released = await presenceService.releaseLock(
    workflowId,
    nodeId,
    socket.data.userId
  );

  if (released) {
    socket.emit('unlock_ack', { nodeId });

    // Broadcast to all in room (Redis adapter will sync across instances)
    socket.to(room.roomName).emit('lock_released', {
      workflowId,
      nodeId,
      userId: socket.data.userId,
    });
  }
}
