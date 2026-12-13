import { createServer, IncomingMessage, ServerResponse } from 'http';
import { Server } from 'socket.io';
import { createAdapter } from '@socket.io/redis-adapter';
import type { Server as IOServer, Socket } from './types/socket.js';
import { config } from './config/index.js';
import { logger } from './utils/logger.js';
import { guardSocketHandlers } from './utils/guardSocketHandlers.js';
import { redis } from './lib/redis.js';
import { db } from './lib/database.js';
import { roomManager } from './rooms/manager.js';
import { presenceService } from './services/redisPresenceService.js';
import { CHANNELS } from './utils/channels.js';

// Middleware
import { authMiddleware } from './middleware/auth.js';
import { checkRateLimit } from './middleware/rateLimit.js';
import { checkWritePermission } from './utils/permissions.js';
import { cursorThrottle } from './utils/throttle.js';
import { idleTracker } from './utils/idleTracker.js';
import { statsTracker } from './utils/statsTracker.js';

// Handlers
import { handleConnection, handleDisconnect } from './handlers/connection.js';
import { handleJoinWorkflow, handleLeaveWorkflow } from './handlers/workflow.js';
import { handlePatch } from './handlers/patch.js';
import { handleCursor, handleCursorMove } from './handlers/cursor.js';
import { handleLock, handleUnlock } from './handlers/lock.js';
import {
  handleWorkflowCreate,
  handleWorkflowDelete,
  handleNodeAdd,
  handleNodeDelete,
  handleNodeUpdate,
  handleNodeMove,
  handleNodesMove,
  handleNodeDuplicate,
  handleNodeToggleEnabled,
  handleEdgeConnect,
  handleEdgeDisconnect,
  handleInputParamsUpdate,
  handleWorkflowMetadataUpdate,
  handleBatch,
  handleWorkflowExternalSync,
} from './handlers/workflowEvents.js';

// Types for event handlers
import type {
  WorkflowCreateEvent,
  WorkflowDeleteEvent,
  NodeAddEvent,
  NodeDeleteEvent,
  NodeUpdateEvent,
  NodeMoveEvent,
  NodesMoveEvent,
  NodeDuplicateEvent,
  NodeToggleEnabledEvent,
  EdgeConnectEvent,
  EdgeDisconnectEvent,
  InputParamsUpdateEvent,
  WorkflowMetadataUpdateEvent,
  BatchOperationEvent,
  CursorMoveEvent,
  WorkflowExternalSyncEvent,
} from './types/socket.js';

let io: IOServer;

async function main(): Promise<void> {
  logger.info('Starting ModuleX WebSocket Server...');

  // Connect to Redis
  await redis.connect();
  logger.info('Connected to Redis');

  // Test database connection
  await db.query('SELECT 1');
  logger.info('Connected to PostgreSQL');

  // In-container health check
  const httpServer = createServer(async (req: IncomingMessage, res: ServerResponse) => {
    const url = new URL(req.url || '/', `http://${req.headers.host}`);
    const pathname = url.pathname;

    // Health check (public)
    if (pathname === '/health') {
      res.writeHead(200, { 'Content-Type': 'application/json' });
      res.end(JSON.stringify({
        status: 'healthy',
        uptime: process.uptime(),
        rooms: roomManager.getRoomCount(),
        connections: io?.engine?.clientsCount ?? 0,
        timestamp: new Date().toISOString(),
      }));
      return;
    }

    // Default response for other paths
    res.writeHead(404, { 'Content-Type': 'application/json' });
    res.end(JSON.stringify({ error: 'Not found' }));
  });

  // Create Socket.io server
  io = new Server(httpServer, {
    cors: {
      origin: config.FRONTEND_URL,
      credentials: true,
    },
    transports: ['websocket', 'polling'],
  }) as IOServer;

  // Configure Redis adapter for horizontal scaling
  // This allows multiple server instances to broadcast messages to each other
  io.adapter(createAdapter(redis.publisher, redis.subscriber));
  logger.info('Socket.io Redis adapter configured');

  // Initialize room manager
  roomManager.initialize(io);

  // Initialize idle tracker for server-side timeout detection
  idleTracker.initialize(io);


  // Authentication middleware
  io.use(authMiddleware);

  // Connection handler
  io.on('connection', async (socket: Socket) => {
    // ============================================================
    // IMPORTANT: Register ALL event handlers SYNCHRONOUSLY first,
    // before any await. This prevents race conditions where the
    // client emits an event (e.g. join-workflow) before the handler
    // is registered, causing the event to be silently dropped.
    // ============================================================

    // Every handler registered below is wrapped so its failure cannot take the
    // process down. Must run BEFORE the first socket.on, or that one escapes.
    guardSocketHandlers(socket);

    // Initialize idle state (synchronous)
    socket.data.isIdle = false;

    // Workflow management
    socket.on('join-workflow', async (data: { workflowId: string }) => {
      if (await checkRateLimit(socket)) {
        await handleJoinWorkflow(socket, data);
      }
    });

    socket.on('leave-workflow', async () => {
      if (await checkRateLimit(socket)) {
        await handleLeaveWorkflow(socket);
      }
    });

    // Patch handling (write permission required)
    socket.on('patch', async (data: { version: number; patches: unknown[] }) => {
      if (await checkRateLimit(socket) && checkWritePermission(socket)) {
        await handlePatch(socket, data);
      }
    });

    // Cursor and lock
    socket.on('cursor', async (data: { nodeId: string | null }) => {
      await handleCursor(socket, data);
    });

    socket.on('cursor:move', (data: CursorMoveEvent) => {
      handleCursorMove(socket, data);
    });

    socket.on('lock', async (data: { nodeId: string }) => {
      if (await checkRateLimit(socket) && checkWritePermission(socket)) {
        await handleLock(socket, data);
      }
    });

    socket.on('unlock', async (data: { nodeId: string }) => {
      if (checkWritePermission(socket)) {
        await handleUnlock(socket, data);
      }
    });

    // Node events (write permission required)
    socket.on('node:add', async (data: NodeAddEvent) => {
      if (await checkRateLimit(socket) && checkWritePermission(socket)) {
        handleNodeAdd(socket, data);
      }
    });

    socket.on('node:delete', async (data: NodeDeleteEvent) => {
      if (await checkRateLimit(socket) && checkWritePermission(socket)) {
        handleNodeDelete(socket, data);
      }
    });

    socket.on('node:update', async (data: NodeUpdateEvent) => {
      if (await checkRateLimit(socket) && checkWritePermission(socket)) {
        handleNodeUpdate(socket, data);
      }
    });

    socket.on('node:move', async (data: NodeMoveEvent) => {
      if (await checkRateLimit(socket) && checkWritePermission(socket)) {
        handleNodeMove(socket, data);
      }
    });

    socket.on('nodes:move', async (data: NodesMoveEvent) => {
      if (await checkRateLimit(socket) && checkWritePermission(socket)) {
        handleNodesMove(socket, data);
      }
    });

    socket.on('node:duplicate', async (data: NodeDuplicateEvent) => {
      if (await checkRateLimit(socket) && checkWritePermission(socket)) {
        handleNodeDuplicate(socket, data);
      }
    });

    socket.on('node:toggle-enabled', async (data: NodeToggleEnabledEvent) => {
      if (await checkRateLimit(socket) && checkWritePermission(socket)) {
        handleNodeToggleEnabled(socket, data);
      }
    });

    // Edge events (write permission required)
    socket.on('edge:connect', async (data: EdgeConnectEvent) => {
      if (await checkRateLimit(socket) && checkWritePermission(socket)) {
        handleEdgeConnect(socket, data);
      }
    });

    socket.on('edge:disconnect', async (data: EdgeDisconnectEvent) => {
      if (await checkRateLimit(socket) && checkWritePermission(socket)) {
        handleEdgeDisconnect(socket, data);
      }
    });

    // Workflow events (write permission required)
    socket.on('workflow:create', async (data: WorkflowCreateEvent) => {
      if (await checkRateLimit(socket) && checkWritePermission(socket)) {
        await handleWorkflowCreate(socket, data);
      }
    });

    socket.on('workflow:delete', async (data: WorkflowDeleteEvent) => {
      if (await checkRateLimit(socket) && checkWritePermission(socket)) {
        await handleWorkflowDelete(socket, data);
      }
    });

    socket.on('input-params:update', async (data: InputParamsUpdateEvent) => {
      if (await checkRateLimit(socket) && checkWritePermission(socket)) {
        await handleInputParamsUpdate(socket, data);
      }
    });

    socket.on('workflow:metadata-update', async (data: WorkflowMetadataUpdateEvent) => {
      if (await checkRateLimit(socket) && checkWritePermission(socket)) {
        handleWorkflowMetadataUpdate(socket, data);
      }
    });

    // Batch operations (write permission required)
    socket.on('batch', async (data: BatchOperationEvent) => {
      if (await checkRateLimit(socket) && checkWritePermission(socket)) {
        handleBatch(socket, data);
      }
    });

    // External sync (from composer or other external sources)
    socket.on('workflow:external-sync', async (data: WorkflowExternalSyncEvent) => {
      await handleWorkflowExternalSync(socket, data);
    });

    // Idle state management
    socket.on('user:idle', async () => {
      socket.data.isIdle = true;

      // Update Redis presence
      await presenceService.setIdleState(
        socket.data.userId,
        socket.data.organizationId,
        true
      );

      // Update room state and broadcast
      const workflowId = socket.data.currentWorkflowId;
      if (workflowId) {
        const room = roomManager.getRoom(workflowId);
        if (room) {
          // Update in-memory room state
          room.setIdleState(socket.data.userId, true);

          // Broadcast to other users
          room.broadcast('user_idle_changed', {
            userId: socket.data.userId,
            userName: socket.data.userName,
            isIdle: true,
            workflowId,
          }, socket.data.userId);
        }
      }

      // Track idle stats (O(1) in-memory counter)
      statsTracker.onIdleChange(socket.data.organizationId, true);


      logger.debug({ userId: socket.data.userId }, 'User became idle');
    });

    socket.on('user:active', async () => {
      socket.data.isIdle = false;

      // Track active stats (O(1) in-memory counter)
      statsTracker.onIdleChange(socket.data.organizationId, false);

      // Record activity for server-side idle tracking
      idleTracker.recordActivity(socket.data.userId);

      // Update Redis presence
      await presenceService.setIdleState(
        socket.data.userId,
        socket.data.organizationId,
        false
      );

      // Update room state and broadcast
      const workflowId = socket.data.currentWorkflowId;
      if (workflowId) {
        const room = roomManager.getRoom(workflowId);
        if (room) {
          // Update in-memory room state
          room.setIdleState(socket.data.userId, false);

          // Broadcast to other users
          room.broadcast('user_idle_changed', {
            userId: socket.data.userId,
            userName: socket.data.userName,
            isIdle: false,
            workflowId,
          }, socket.data.userId);
        }
      }


      logger.debug({ userId: socket.data.userId }, 'User became active');
    });

    // Status queries
    socket.on('get-status', () => {
      socket.emit('status', {
        connected: true,
        organizationId: socket.data.organizationId,
        currentWorkflowId: socket.data.currentWorkflowId,
        cursorNodeId: null,
        lockedNodeId: null,
        connectedAt: new Date().toISOString(),
      });
    });

    socket.on('get-org-users', async () => {
      const users = await presenceService.getOrgUsers(socket.data.organizationId);
      socket.emit('org_users', { users });
    });

    // Workflows list request (on-demand refresh)
    socket.on('request-workflows-list', async () => {
      try {
        const { getWorkflowsList } = await import('./services/workflowService.js');
        const workflowsList = await getWorkflowsList(socket.data.organizationId);
        socket.emit('workflows_list', workflowsList);
        logger.debug({
          userId: socket.data.userId,
          organizationId: socket.data.organizationId,
          workflowCount: workflowsList.total,
        }, 'Sent workflows list on request');
      } catch (err) {
        logger.error({ err, userId: socket.data.userId }, 'Failed to send workflows list on request');
        socket.emit('error', {
          code: 'workflows_list_failed',
          message: 'Failed to fetch workflows list',
        });
      }
    });

    // Disconnect
    socket.on('disconnect', async () => {
      // Clean up throttle entry for this user
      cursorThrottle.remove(socket.data.userId);

      // Clean up idle tracker entry
      idleTracker.remove(socket.data.userId);

      // Track disconnect stats (O(1) in-memory counter)
      statsTracker.onDisconnect(socket.data.organizationId, socket.data.isIdle || false);

      // Clean up presence in Redis
      const { workflowId, releasedLocks } = await presenceService.userDisconnected(
        socket.data.userId,
        socket.data.organizationId
      );

      // Broadcast lock releases if any
      if (workflowId && releasedLocks.length > 0) {
        io.to(`workflow:${workflowId}`).emit('locks_released', {
          workflowId,
          nodeIds: releasedLocks,
          userId: socket.data.userId,
        });
      }


      handleDisconnect(socket);
    });

    // ============================================================
    // ASYNC operations AFTER all handlers are registered.
    // This ensures no events are dropped during await gaps.
    // ============================================================

    // Start tracking user activity for server-side idle detection
    idleTracker.recordActivity(socket.data.userId);

    // Track connection stats (O(1) in-memory counter)
    statsTracker.onConnect(socket.data.organizationId);


    // Async: send connection confirmation and workflows list
    await handleConnection(socket);

    // Async: register user presence in Redis
    await presenceService.userConnected({
      userId: socket.data.userId,
      userName: socket.data.userName,
      email: socket.data.email,
      color: socket.data.color,
      organizationId: socket.data.organizationId,
      socketId: socket.id,
    });
  });

  // Subscribe to Python backend events
  await redis.subscriber.subscribe(CHANNELS.workflowUpdated);
  await redis.subscriber.subscribe(CHANNELS.workflowDeleted);

  redis.subscriber.on('message', (channel: string, message: string) => {
    try {
      const data = JSON.parse(message);

      if (channel === CHANNELS.workflowUpdated) {
        const room = roomManager.getRoom(data.workflow_id);
        if (room) {
          io.to(room.roomName).emit('workflow:external-updated', {
            workflowId: data.workflow_id,
            version: data.version ?? 0,
            source: data.source ?? 'api',
            workflow: data.workflow ?? {},
            input: data.input ?? undefined,
            changesMade: data.changes_made,
            editedBy: data.edited_by,
            timestamp: data.timestamp ?? new Date().toISOString(),
          });
        }
      }

      if (channel === CHANNELS.workflowDeleted) {
        const room = roomManager.getRoom(data.workflow_id);
        if (room) {
          io.to(room.roomName).emit('error', {
            code: 'workflow_deleted',
            message: 'This workflow has been deleted.',
          });
          roomManager.removeRoom(data.workflow_id);
        }
      }
    } catch (err) {
      logger.error({ err, channel, message }, 'Error handling Redis message');
    }
  });

  // Graceful shutdown
  const shutdown = async (signal: string) => {
    logger.info({ signal }, 'Shutting down...');

    // Clean up throttle timers
    cursorThrottle.shutdown();

    // Clean up idle tracker
    idleTracker.shutdown();


    await presenceService.shutdown();
    await roomManager.shutdown();
    await redis.disconnect();
    await db.close();

    httpServer.close(() => {
      logger.info('Server closed');
      process.exit(0);
    });
  };

  process.on('SIGTERM', () => shutdown('SIGTERM'));
  process.on('SIGINT', () => shutdown('SIGINT'));

  // Start server
  httpServer.listen(config.PORT, '127.0.0.1', () => {
    logger.info({ port: config.PORT }, 'Server started');
  });
}

main().catch((err) => {
  logger.fatal({ err }, 'Failed to start server');
  process.exit(1);
});
