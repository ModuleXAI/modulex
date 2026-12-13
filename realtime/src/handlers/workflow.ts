import type { Socket, JoinedPayload } from '../types/socket.js';
import type { FullWorkflowSchema } from '../rooms/types.js';
import { roomManager } from '../rooms/manager.js';
import { presenceService } from '../services/redisPresenceService.js';
import { getWorkflow } from '../services/workflowService.js';
import { logger } from '../utils/logger.js';

export async function handleJoinWorkflow(
  socket: Socket,
  data: { workflowId: string }
): Promise<void> {
  const { workflowId } = data;

  // Validate workflow exists and user has access
  const workflow = await getWorkflow(workflowId);
  if (!workflow) {
    socket.emit('error', {
      code: 'workflow_not_found',
      message: 'Workflow not found',
    });
    return;
  }

  // Check organization match
  if (workflow.organizationId !== socket.data.organizationId) {
    socket.emit('error', {
      code: 'access_denied',
      message: 'Workflow belongs to different organization',
    });
    return;
  }

  // Leave current room if different
  if (socket.data.currentWorkflowId && socket.data.currentWorkflowId !== workflowId) {
    await roomManager.handleUserLeave(socket);
  }

  // Build full schema from DB columns
  // input and config come from separate columns, workflow comes from workflow_schema
  const dbSchema = workflow.workflowSchema as Record<string, unknown>;
  const fullSchema: FullWorkflowSchema = {
    input: workflow.input,                                              // From input column
    config: workflow.config,                                            // From config column
    stream: (dbSchema.stream || {}) as Record<string, unknown>,         // From workflow_schema
    workflow: (dbSchema.workflow || dbSchema) as FullWorkflowSchema['workflow'],
  };

  // Already in this room?
  if (socket.data.currentWorkflowId === workflowId) {
    const room = roomManager.getRoom(workflowId);
    const [users, nodeLocks] = await Promise.all([
      presenceService.getRoomUsers(workflowId, socket.data.organizationId),
      presenceService.getRoomLocks(workflowId),
    ]);

    // Use room's schema if available, otherwise use DB schema
    const roomSchema = room?.fullSchema || fullSchema;

    socket.emit('joined', {
      workflowId,
      version: room?.version || 0,
      workflow: roomSchema.workflow as unknown as Record<string, unknown>,
      input: roomSchema.input,
      config: roomSchema.config,
      stream: roomSchema.stream,
      liveDeploymentId: workflow.liveDeploymentId,
      users,
      nodeLocks,
      alreadyJoined: true,
    });
    return;
  }

  // Join room
  const room = await roomManager.getOrCreateRoom(workflowId, socket.data.organizationId);

  // Set full schema if not already set (new room)
  if (!room.fullSchema) {
    room.setFullSchema(fullSchema);
    logger.debug({
      workflowId,
      nodeCount: fullSchema.workflow?.nodes?.length || 0,
    }, 'Full schema loaded into room');
  }

  room.addUser(socket);

  // Track presence in Redis (for horizontal scaling)
  await presenceService.joinRoom(
    socket.data.userId,
    socket.data.organizationId,
    workflowId
  );

  // Get users and locks from Redis
  const [users, nodeLocks] = await Promise.all([
    presenceService.getRoomUsers(workflowId, socket.data.organizationId),
    presenceService.getRoomLocks(workflowId),
  ]);

  // Use room's schema (which may have been updated since loading)
  const roomSchema = room.fullSchema!;

  const response: JoinedPayload = {
    workflowId,
    version: room.version,
    workflow: roomSchema.workflow as unknown as Record<string, unknown>,
    input: roomSchema.input,
    config: roomSchema.config,
    stream: roomSchema.stream,
    liveDeploymentId: workflow.liveDeploymentId,
    users,
    nodeLocks,
  };

  socket.emit('joined', response);

  logger.info({
    userId: socket.data.userId,
    workflowId,
  }, 'User joined workflow');
}

export async function handleLeaveWorkflow(socket: Socket): Promise<void> {
  const workflowId = socket.data.currentWorkflowId;

  if (workflowId) {
    // Track leaving in Redis
    await presenceService.leaveRoom(
      socket.data.userId,
      socket.data.organizationId,
      workflowId
    );
  }

  await roomManager.handleUserLeave(socket);

  socket.emit('left', {
    workflowId,
    success: true,
  });
}
