import type { Socket, CursorMoveEvent } from '../types/socket.js';
import { roomManager } from '../rooms/manager.js';
import { presenceService } from '../services/redisPresenceService.js';
import { cursorThrottle } from '../utils/throttle.js';

/**
 * Handle node-based cursor update (which node is being hovered)
 * This updates Redis for persistence and broadcasts presence
 */
export async function handleCursor(
  socket: Socket,
  data: { nodeId: string | null }
): Promise<void> {
  const { nodeId } = data;
  const workflowId = socket.data.currentWorkflowId;

  if (!workflowId) return;

  const room = roomManager.getRoom(workflowId);
  if (!room) return;

  // Update cursor in Redis
  await presenceService.updateCursor(
    socket.data.userId,
    socket.data.organizationId,
    nodeId
  );

  // Also update local room state for broadcasting
  room.updateCursor(socket.data.userId, nodeId);
}

/**
 * Handle real-time cursor position on canvas (x, y coordinates)
 * This is high-frequency, so we throttle on server-side (50ms per user)
 * and only broadcast without Redis persistence
 */
export function handleCursorMove(
  socket: Socket,
  data: CursorMoveEvent
): void {
  const workflowId = socket.data.currentWorkflowId;

  if (!workflowId) return;

  // Server-side throttle: skip if user sent another event within 50ms
  if (!cursorThrottle.shouldExecute(socket.data.userId)) {
    return;
  }

  const room = roomManager.getRoom(workflowId);
  if (!room) return;

  // Broadcast cursor position to other users in the room
  room.broadcast('cursor_moved', {
    workflowId,
    userId: socket.data.userId,
    userName: socket.data.userName,
    color: socket.data.color,
    x: data.x,
    y: data.y,
    nodeId: data.nodeId,
  }, socket.data.userId);
}
