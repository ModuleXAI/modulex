import type { Socket } from '../types/socket.js';
import { roomManager } from '../rooms/manager.js';
import { logger } from '../utils/logger.js';

export async function handlePatch(
  socket: Socket,
  data: { version: number; patches: unknown[] }
): Promise<void> {
  const { version, patches } = data;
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

  const result = room.handlePatch(socket.data.userId, version, patches);

  if (result.success) {
    // Acknowledge to sender
    socket.emit('patch_ack', { version: result.version! });

    // Broadcast to others
    socket.to(room.roomName).emit('patch', {
      workflowId,
      version: result.version!,
      patches,
      userId: socket.data.userId,
      userName: socket.data.userName,
    });
  } else if (result.error === 'version_conflict') {
    socket.emit('conflict', {
      yourVersion: version,
      serverVersion: result.version!,
      resolution: 'rebase',
    });
  } else {
    socket.emit('error', {
      code: result.error || 'patch_failed',
      message: 'Failed to apply patch',
    });
  }
}
