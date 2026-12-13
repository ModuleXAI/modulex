import type { Socket } from '../types/socket.js';
import { roomManager } from '../rooms/manager.js';
import { getWorkflowsList } from '../services/workflowService.js';
import { logger } from '../utils/logger.js';

export async function handleConnection(socket: Socket): Promise<void> {
  logger.info({
    userId: socket.data.userId,
    userName: socket.data.userName,
    organizationId: socket.data.organizationId,
  }, 'User connected');

  // Send connection confirmation
  socket.emit('connected', {
    userId: socket.data.userId,
    userName: socket.data.userName,
    color: socket.data.color,
    organizationId: socket.data.organizationId,
  });

  // Send workflows list for this organization
  try {
    const workflowsList = await getWorkflowsList(socket.data.organizationId);
    socket.emit('workflows_list', workflowsList);
    logger.debug({
      userId: socket.data.userId,
      organizationId: socket.data.organizationId,
      workflowCount: workflowsList.total,
    }, 'Sent workflows list on connection');
  } catch (err) {
    logger.error({ err, userId: socket.data.userId }, 'Failed to send workflows list on connection');
  }
}

export async function handleDisconnect(socket: Socket): Promise<void> {
  logger.info({
    userId: socket.data.userId,
    userName: socket.data.userName,
  }, 'User disconnecting');

  // Leave current workflow room
  await roomManager.handleUserLeave(socket);
}
