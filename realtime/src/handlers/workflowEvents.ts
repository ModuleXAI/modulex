import type {
  Socket,
  NodeSchema,
  EdgeSchema,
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
  WorkflowCreateEvent,
  WorkflowDeleteEvent,
  BatchOperationEvent,
  WorkflowEvent,
  WorkflowExternalSyncEvent,
} from '../types/socket.js';
import type { FullWorkflowSchema } from '../rooms/types.js';
import type { Operation, WorkflowOperation } from '../services/workflowService.js';
import { createWorkflow, deleteWorkflow, getWorkflow, updateInput, getWorkflowsList } from '../services/workflowService.js';
import { roomManager } from '../rooms/manager.js';
import { createNodeStateField } from '../services/stateSchemaService.js';
import { generateWorkflowName, generateDefaultWorkflowSchema } from '../utils/workflowNameGenerator.js';
import { logger } from '../utils/logger.js';
import { normalizeNodeConfig, normalizeNodeUpdates } from '../utils/nodeNormalizer.js';
import { buildMovePatches } from './movePatches.js';

// ============ HELPERS ============

function sendAck(socket: Socket, version: number): void {
  socket.emit('ack', { version });
}

function sendConflict(socket: Socket, clientVersion: number, serverVersion: number): void {
  socket.emit('conflict', {
    yourVersion: clientVersion,
    serverVersion,
    resolution: 'rebase',
  });
}

function sendError(socket: Socket, code: string, message: string): void {
  socket.emit('error', { code, message });
}

// ============ WORKFLOW CREATE HANDLER ============

export async function handleWorkflowCreate(socket: Socket, data: WorkflowCreateEvent): Promise<void> {
  try {
    const { payload } = data;

    // Generate name if not provided
    const workflowName = payload.name || generateWorkflowName();

    // Generate default schema
    const schema = generateDefaultWorkflowSchema(
      workflowName,
      socket.data.email,
      payload.description || '',
      payload.tags || []
    );

    // Create workflow in database
    const workflow = await createWorkflow(
      socket.data.organizationId,
      socket.data.userId,
      workflowName,
      schema
    );

    // Send response to creator
    socket.emit('workflow:created', {
      workflowId: workflow.id,
      workflow: workflow.workflowSchema,
      version: workflow.editVersion,
      createdBy: {
        userId: socket.data.userId,
        userName: socket.data.userName,
        email: socket.data.email,
      },
      createdAt: workflow.createdAt.toISOString(),
    });

    logger.info({
      workflowId: workflow.id,
      workflowName,
      userId: socket.data.userId,
      organizationId: socket.data.organizationId,
    }, 'Workflow created');

    // Broadcast updated workflows list to all organization users
    try {
      const workflowsList = await getWorkflowsList(socket.data.organizationId);
      const io = socket.nsp.server;
      io.to(`org:${socket.data.organizationId}`).emit('workflows_list', workflowsList);
      logger.debug({
        organizationId: socket.data.organizationId,
        workflowCount: workflowsList.total,
      }, 'Broadcasted workflows list after create');
    } catch (broadcastErr) {
      logger.error({ err: broadcastErr }, 'Failed to broadcast workflows list after create');
    }

  } catch (err) {
    logger.error({ err, userId: socket.data.userId }, 'Failed to create workflow');
    sendError(socket, 'create_failed', 'Failed to create workflow');
  }
}

// ============ WORKFLOW DELETE HANDLER ============

export async function handleWorkflowDelete(socket: Socket, data: WorkflowDeleteEvent): Promise<void> {
  try {
    const { workflowId } = data.payload;

    // Verify workflow exists and belongs to the same organization
    const workflow = await getWorkflow(workflowId);
    if (!workflow) {
      sendError(socket, 'workflow_not_found', 'Workflow not found');
      return;
    }

    // Check organization match
    if (workflow.organizationId !== socket.data.organizationId) {
      sendError(socket, 'access_denied', 'Workflow belongs to different organization');
      return;
    }

    // Get the room before deletion to broadcast to users
    const room = roomManager.getRoom(workflowId);

    // Delete from database
    const deleted = await deleteWorkflow(workflowId);
    if (!deleted) {
      sendError(socket, 'delete_failed', 'Failed to delete workflow');
      return;
    }

    const deletedPayload = {
      workflowId,
      deletedBy: {
        userId: socket.data.userId,
        userName: socket.data.userName,
        email: socket.data.email,
      },
      deletedAt: new Date().toISOString(),
    };

    // Broadcast to all users in the room (including sender)
    if (room) {
      room.broadcast('workflow:deleted', deletedPayload);
      // Remove the room
      roomManager.removeRoom(workflowId);
    } else {
      // If no room, just send to the deleter
      socket.emit('workflow:deleted', deletedPayload);
    }

    logger.info({
      workflowId,
      userId: socket.data.userId,
      organizationId: socket.data.organizationId,
    }, 'Workflow deleted');

    // Broadcast updated workflows list to all organization users
    try {
      const workflowsList = await getWorkflowsList(socket.data.organizationId);
      const io = socket.nsp.server;
      io.to(`org:${socket.data.organizationId}`).emit('workflows_list', workflowsList);
      logger.debug({
        organizationId: socket.data.organizationId,
        workflowCount: workflowsList.total,
      }, 'Broadcasted workflows list after delete');
    } catch (broadcastErr) {
      logger.error({ err: broadcastErr }, 'Failed to broadcast workflows list after delete');
    }

  } catch (err) {
    logger.error({ err, userId: socket.data.userId }, 'Failed to delete workflow');
    sendError(socket, 'delete_failed', 'Failed to delete workflow');
  }
}

// ============ NODE HANDLERS ============

export function handleNodeAdd(socket: Socket, data: NodeAddEvent): void {
  const workflowId = socket.data.currentWorkflowId;
  if (!workflowId) {
    sendError(socket, 'not_in_workflow', 'Not in a workflow');
    return;
  }

  const room = roomManager.getRoom(workflowId);
  if (!room) {
    sendError(socket, 'room_not_found', 'Room not found');
    return;
  }

  // Version check
  if (!room.checkVersion(data.version)) {
    sendConflict(socket, data.version, room.version);
    return;
  }

  const { node } = data.payload;

  // Normalize node config structure
  const normalizedNode = normalizeNodeConfig(node);

  // Build patches
  const patches: WorkflowOperation[] = [
    { op: 'add_node', nodeId: normalizedNode.id, node: normalizedNode },
  ];

  // Add state_schema field for new node (skip __start__)
  if (normalizedNode.id !== '__start__') {
    const field = createNodeStateField(normalizedNode);
    patches.push({
      op: 'add',
      path: `/workflow/state_schema/fields/${normalizedNode.id}`,
      value: field,
    });
  }

  // Apply patches
  const result = room.applyWorkflowPatches(socket.data.userId, patches);

  if (!result.success) {
    sendError(socket, result.error || 'patch_failed', 'Failed to add node');
    return;
  }

  // Send ack to sender
  sendAck(socket, result.version);

  // Broadcast to others
  room.broadcast('node:added', {
    type: 'node:added',
    workflowId,
    version: result.version,
    userId: socket.data.userId,
    userName: socket.data.userName,
    payload: { node: normalizedNode },
  }, socket.data.userId);

  logger.debug({ workflowId, nodeId: normalizedNode.id, userId: socket.data.userId }, 'Node added');
}

export function handleNodeDelete(socket: Socket, data: NodeDeleteEvent): void {
  const workflowId = socket.data.currentWorkflowId;
  if (!workflowId) {
    sendError(socket, 'not_in_workflow', 'Not in a workflow');
    return;
  }

  const room = roomManager.getRoom(workflowId);
  if (!room) {
    sendError(socket, 'room_not_found', 'Room not found');
    return;
  }

  if (!room.checkVersion(data.version)) {
    sendConflict(socket, data.version, room.version);
    return;
  }

  const { nodeId } = data.payload;

  const deletedEdges = (room.workflow?.edges ?? [])
    .filter((edge) => edge.source === nodeId || edge.target === nodeId)
    .map((edge) => `${edge.source}:${edge.target}`);

  const patches: WorkflowOperation[] = [
    ...room.getRoutingCleanupPatches(nodeId),
    ...room.getContainerMembershipCleanupPatches(nodeId),
    { op: 'remove_node_edges', nodeId },
    { op: 'remove_node', nodeId },
  ];

  if (room.workflow?.state_schema?.fields && nodeId in room.workflow.state_schema.fields) {
    patches.push({ op: 'remove', path: `/workflow/state_schema/fields/${nodeId}` });
  }

  // Apply patches
  const result = room.applyWorkflowPatches(socket.data.userId, patches);

  if (!result.success) {
    sendError(socket, result.error || 'patch_failed', 'Failed to delete node');
    return;
  }

  // Send ack
  sendAck(socket, result.version);

  // Broadcast
  room.broadcast('node:deleted', {
    type: 'node:deleted',
    workflowId,
    version: result.version,
    userId: socket.data.userId,
    userName: socket.data.userName,
    payload: { nodeId, deletedEdges },
  }, socket.data.userId);

  logger.debug({ workflowId, nodeId, deletedEdges, userId: socket.data.userId }, 'Node deleted');
}

export function handleNodeUpdate(socket: Socket, data: NodeUpdateEvent): void {
  const workflowId = socket.data.currentWorkflowId;
  if (!workflowId) {
    sendError(socket, 'not_in_workflow', 'Not in a workflow');
    return;
  }

  const room = roomManager.getRoom(workflowId);
  if (!room) {
    sendError(socket, 'room_not_found', 'Room not found');
    return;
  }

  if (!room.checkVersion(data.version)) {
    sendConflict(socket, data.version, room.version);
    return;
  }

  const { nodeId, updates } = data.payload;

  // Get node to determine type for normalization
  const node = room.getNode(nodeId);

  // Normalize updates if node exists (handle root-level config keys)
  const normalizedUpdates = node
    ? normalizeNodeUpdates(updates as Record<string, unknown>, node.type)
    : updates;

  // Build patches for each update.
  //
  // `add`, not `replace`. These read as required fields because this service's
  // NodeSchema declares them so, but that is a TypeScript-side invariant, not a
  // stored-data one: the backend's NodeDefinition has `name` and `description`
  // as Optional[str] = None, `enabled` with a default, and does not declare
  // `config` at all (a before-validator consumes and drops it). Every current
  // writer happens to emit all of them, but that is an unenforced convention —
  // an import, a template or an API client can produce a node without them, and
  // then `replace` would reject the whole batch. Only x/y are genuinely
  // required, and those keep `replace` (see movePatches.ts).
  const patches: WorkflowOperation[] = [];

  if (normalizedUpdates.name !== undefined) {
    patches.push({
      op: 'update_node',
      nodeId,
      patch: { op: 'add', path: '/name', value: normalizedUpdates.name },
    });
    // Update state_schema description (skipped when the node has no state field)
    patches.push(...stateFieldDescriptionPatches(room, nodeId, normalizedUpdates.name));
  }

  if (normalizedUpdates.description !== undefined) {
    patches.push({
      op: 'update_node',
      nodeId,
      patch: { op: 'add', path: '/description', value: normalizedUpdates.description },
    });
  }

  if (normalizedUpdates.enabled !== undefined) {
    patches.push({
      op: 'update_node',
      nodeId,
      patch: { op: 'add', path: '/enabled', value: normalizedUpdates.enabled },
    });
  }

  // Root-level node fields. They must be named explicitly: anything not listed here is routed
  // into `config` by the normalizer, and `parent_id` landing there means the backend reads no
  // membership at all — containers stop existing, silently, with every node still on the canvas.
  //
  // Container membership and the converted coordinates travel in the SAME batch on purpose. The
  // frontend owns the absolute <-> container-relative conversion; sending them apart makes the
  // node visibly jump on every other client.
  for (const field of ['parent_id', 'port_orientation', 'render_height', 'x', 'y'] as const) {
    if (normalizedUpdates[field] !== undefined) {
      patches.push({
        op: 'update_node',
        nodeId,
        patch: { op: 'add', path: `/${field}`, value: normalizedUpdates[field] },
      });
    }
  }

  if (normalizedUpdates.config !== undefined) {
    // Deep merge config
    patches.push({
      op: 'update_node',
      nodeId,
      patch: { op: 'add', path: '/config', value: normalizedUpdates.config },
    });
  }

  if (patches.length === 0) {
    sendAck(socket, room.version);
    return;
  }

  const result = room.applyWorkflowPatches(socket.data.userId, patches);

  if (!result.success) {
    sendError(socket, result.error || 'patch_failed', 'Failed to update node');
    return;
  }

  sendAck(socket, result.version);

  room.broadcast('node:updated', {
    type: 'node:updated',
    workflowId,
    version: result.version,
    userId: socket.data.userId,
    userName: socket.data.userName,
    payload: { nodeId, updates: normalizedUpdates },
  }, socket.data.userId);

  logger.debug({ workflowId, nodeId, updates: normalizedUpdates, userId: socket.data.userId }, 'Node updated');
}

export function handleNodeMove(socket: Socket, data: NodeMoveEvent): void {
  const workflowId = socket.data.currentWorkflowId;
  if (!workflowId) {
    sendError(socket, 'not_in_workflow', 'Not in a workflow');
    return;
  }

  const room = roomManager.getRoom(workflowId);
  if (!room) {
    sendError(socket, 'room_not_found', 'Room not found');
    return;
  }

  if (!room.checkVersion(data.version)) {
    sendConflict(socket, data.version, room.version);
    return;
  }

  const { nodeId, position } = data.payload;

  // __start__ remains a document-level patch. Regular nodes are addressed by
  // id and resolved when the row is locked. Empty means non-finite coordinates.
  const patches = buildMovePatches(nodeId, position);
  if (patches.length === 0) {
    logger.warn({
      workflowId,
      nodeId,
      hasWorkflow: !!room.workflow,
      nodeCount: room.workflow?.nodes?.length || 0,
      availableNodes: room.workflow?.nodes?.map(n => n.id) || [],
    }, 'Node move rejected (non-finite position)');
    sendError(socket, 'invalid_position', 'Invalid node position');
    return;
  }

  const result = room.applyWorkflowPatches(socket.data.userId, patches);

  if (!result.success) {
    sendError(socket, result.error || 'patch_failed', 'Failed to move node');
    return;
  }

  sendAck(socket, result.version);

  // payload carries nodeId, so __start__ rides through to peers unchanged —
  // the FE remote handler applies by node id and __start__ is a node in its
  // ReactFlow state. No FE remote-handler change needed.
  room.broadcast('node:moved', {
    type: 'node:moved',
    workflowId,
    version: result.version,
    userId: socket.data.userId,
    payload: { nodeId, position },
  }, socket.data.userId);
}

export function handleNodesMove(socket: Socket, data: NodesMoveEvent): void {
  const workflowId = socket.data.currentWorkflowId;
  if (!workflowId) {
    sendError(socket, 'not_in_workflow', 'Not in a workflow');
    return;
  }

  const room = roomManager.getRoom(workflowId);
  if (!room) {
    sendError(socket, 'room_not_found', 'Room not found');
    return;
  }

  if (!room.checkVersion(data.version)) {
    sendConflict(socket, data.version, room.version);
    return;
  }

  const { moves } = data.payload;

  // Each move resolves to its own patch(es); __start__ moves become a single
  // /workflow/start_position add. Non-finite coordinates contribute nothing.
  const patches: WorkflowOperation[] = moves.flatMap((move) =>
    buildMovePatches(move.nodeId, move.position)
  );

  if (patches.length === 0) {
    sendAck(socket, room.version);
    return;
  }

  const result = room.applyWorkflowPatches(socket.data.userId, patches);

  if (!result.success) {
    sendError(socket, result.error || 'patch_failed', 'Failed to move nodes');
    return;
  }

  sendAck(socket, result.version);

  room.broadcast('nodes:moved', {
    type: 'nodes:moved',
    workflowId,
    version: result.version,
    userId: socket.data.userId,
    payload: { moves },
  }, socket.data.userId);
}

export function handleNodeDuplicate(socket: Socket, data: NodeDuplicateEvent): void {
  const workflowId = socket.data.currentWorkflowId;
  if (!workflowId) {
    sendError(socket, 'not_in_workflow', 'Not in a workflow');
    return;
  }

  const room = roomManager.getRoom(workflowId);
  if (!room) {
    sendError(socket, 'room_not_found', 'Room not found');
    return;
  }

  if (!room.checkVersion(data.version)) {
    sendConflict(socket, data.version, room.version);
    return;
  }

  const { sourceNodeId, newNode } = data.payload;

  // Get source node
  const sourceNode = room.getNode(sourceNodeId);
  if (!sourceNode) {
    sendError(socket, 'node_not_found', 'Source node not found');
    return;
  }

  // Create duplicated node and normalize config structure
  const duplicatedNode: NodeSchema = normalizeNodeConfig({
    ...JSON.parse(JSON.stringify(sourceNode)),
    id: newNode.id,
    name: newNode.name,
    x: newNode.x,
    y: newNode.y,
  });

  const patches: WorkflowOperation[] = [
    { op: 'add_node', nodeId: duplicatedNode.id, node: duplicatedNode },
  ];

  // Add state_schema field
  const field = createNodeStateField(duplicatedNode);
  patches.push({
    op: 'add',
    path: `/workflow/state_schema/fields/${duplicatedNode.id}`,
    value: field,
  });

  const result = room.applyWorkflowPatches(socket.data.userId, patches);

  if (!result.success) {
    sendError(socket, result.error || 'patch_failed', 'Failed to duplicate node');
    return;
  }

  sendAck(socket, result.version);

  room.broadcast('node:duplicated', {
    type: 'node:duplicated',
    workflowId,
    version: result.version,
    userId: socket.data.userId,
    userName: socket.data.userName,
    payload: { sourceNodeId, newNode: duplicatedNode },
  }, socket.data.userId);

  logger.debug({ workflowId, sourceNodeId, newNodeId: newNode.id, userId: socket.data.userId }, 'Node duplicated');
}

export function handleNodeToggleEnabled(socket: Socket, data: NodeToggleEnabledEvent): void {
  const workflowId = socket.data.currentWorkflowId;
  if (!workflowId) {
    sendError(socket, 'not_in_workflow', 'Not in a workflow');
    return;
  }

  const room = roomManager.getRoom(workflowId);
  if (!room) {
    sendError(socket, 'room_not_found', 'Room not found');
    return;
  }

  if (!room.checkVersion(data.version)) {
    sendConflict(socket, data.version, room.version);
    return;
  }

  const { nodeId, enabled } = data.payload;

  // `add`: `enabled` has a server-side default, so it is not guaranteed to be
  // present in a stored node. See handleNodeUpdate.
  const patches: WorkflowOperation[] = [
    { op: 'update_node', nodeId, patch: { op: 'add', path: '/enabled', value: enabled } },
  ];

  const result = room.applyWorkflowPatches(socket.data.userId, patches);

  if (!result.success) {
    sendError(socket, result.error || 'patch_failed', 'Failed to toggle node enabled');
    return;
  }

  sendAck(socket, result.version);

  // Reuse node:updated broadcast
  room.broadcast('node:updated', {
    type: 'node:updated',
    workflowId,
    version: result.version,
    userId: socket.data.userId,
    userName: socket.data.userName,
    payload: { nodeId, updates: { enabled } },
  }, socket.data.userId);
}

// ============ EDGE HANDLERS ============

export function handleEdgeConnect(socket: Socket, data: EdgeConnectEvent): void {
  const workflowId = socket.data.currentWorkflowId;
  if (!workflowId) {
    sendError(socket, 'not_in_workflow', 'Not in a workflow');
    return;
  }

  const room = roomManager.getRoom(workflowId);
  if (!room) {
    sendError(socket, 'room_not_found', 'Room not found');
    return;
  }

  if (!room.checkVersion(data.version)) {
    sendConflict(socket, data.version, room.version);
    return;
  }

  const { source, target, sourceHandle, targetHandle } = data.payload;

  // Loop wiring path for either end, when that end is a loop node (new `loop`
  // type or the legacy conditional loop variant). Null for everything else.
  const targetLoopPath = room.loopConfigPath(target);

  const patches: WorkflowOperation[] = [];

  // Add edge (exclude undefined sourceHandle to avoid JSON patch errors)
  const newEdge: { source: string; target: string; sourceHandle?: string; targetHandle?: string } = { source, target };
  if (sourceHandle !== undefined) {
    newEdge.sourceHandle = sourceHandle;
  }
  if (targetHandle !== undefined) {
    newEdge.targetHandle = targetHandle;
  }
  patches.push({ op: 'add_edge', edge: newEdge });

  // If target is a loop node with a known targetHandle, update loop_config.
  // Target-side handles only ever wire loop fields — an incoming edge never
  // writes a branch route.
  if (targetLoopPath && targetHandle) {
    const patch = loopFieldPatch(targetLoopPath, target, targetHandle, source);
    if (patch) patches.push(patch);
  }

  // If the source routes, update its loop_config or its branch targets.
  if (sourceHandle) {
    patches.push(...routingPatchesForHandle(room, source, sourceHandle, target));
  }

  const result = room.applyWorkflowPatches(socket.data.userId, patches);

  if (!result.success) {
    sendError(socket, result.error || 'patch_failed', 'Failed to connect edge');
    return;
  }

  sendAck(socket, result.version);

  room.broadcast('edge:connected', {
    type: 'edge:connected',
    workflowId,
    version: result.version,
    userId: socket.data.userId,
    userName: socket.data.userName,
    payload: { edge: newEdge },
  }, socket.data.userId);

  logger.debug({ workflowId, source, target, sourceHandle, userId: socket.data.userId }, 'Edge connected');
}

/**
 * Map an edge handle id to the loop_config field it writes.
 */
function getLoopConfigFieldForHandle(handle: string): string | null {
  switch (handle) {
    case 'loop-body':
      return 'body_target';
    case 'loop-cycle':
      // The canvas's actual cycle handle id (a TARGET handle: the last node of
      // the body connects back into it). `loop-body-end` below is never emitted.
      return 'body_end';
    case 'loop-body-end':
      // Accepted alias, kept for old clients.
      return 'body_end';
    case 'loop-exit':
      // Accepted alias. The canvas sends the exit as a plain edge with no named
      // handle; exit_target is persisted by the accompanying node:update.
      return 'exit_target';
    default:
      return null;
  }
}

/**
 * Patch for one loop wiring field.
 *
 * `loopPath` comes from `room.loopConfigPath()` and already carries the depth
 * difference between the two shapes — `loop_config` for a `loop` node,
 * `conditional_config/loop_config` for a legacy conditional. Never build this
 * path by hand.
 *
 * `value === null` means "clear": body_end clears to null, the other two to ''.
 *
 * Uses `add`, not `replace` — see the note on unresolvable paths above
 * `applyPatches` in services/workflowService.ts. `body_end` is
 * `Optional[str] = None` and `exit_target` has a server-side default, so both
 * are frequently absent from stored JSON; a `replace` that first sets one would
 * throw and take the whole batch down. On an object member `add` is
 * create-or-overwrite, so it is identical to `replace` whenever the key exists.
 */
function loopFieldPatch(
  loopPath: string,
  nodeId: string,
  handle: string,
  value: string | null
): WorkflowOperation | null {
  const field = getLoopConfigFieldForHandle(handle);
  if (!field) return null;

  const patchValue = value !== null ? value : (field === 'body_end' ? null : '');

  return {
    op: 'update_node',
    nodeId,
    patch: {
      op: 'add',
      path: `/config/${loopPath}/${field}`,
      value: patchValue,
    },
  };
}

/**
 * Patches for a branch handle on an if_else / llm_router / legacy conditional
 * node. `target === null` means "clear".
 *
 * `configKey` must come from `room.routingConfigKey()`.
 *
 * The `routes` mirror is written for every handle. It is kept deliberately: the
 * backend unions branch targets, `routes` values and `default_target` when it
 * builds the allowed target set, so a stale mirror entry is harmless.
 *
 * `usesExpressionBranches` scopes the `condition_N` -> expression_branches[N-1]
 * parsing (see WorkflowRoom.usesExpressionBranchHandles). It must be false for
 * llm_router, whose handle ids ARE user-editable route keys.
 *
 * Every op here is `add`, never `replace` — see the note on unresolvable paths
 * above `applyPatches` in services/workflowService.ts. `default_target` is
 * `Optional[str] = None` server-side and a `routes` key does not exist until it
 * is first wired, so `replace` would throw the first time either is set and
 * reject the whole batch. On an object member `add` is create-or-overwrite, so
 * the resulting document is identical whenever the key already exists.
 *
 * Note these are all object members: `expression_branches/{i}/target` is keyed
 * `target` on the object at index {i}, not the array index itself, so `add`
 * cannot insert-and-shift a branch.
 *
 * Route keys are used as path segments verbatim. That is safe because the
 * backend now rejects `/` and `~` in route keys for both if_else and llm_router
 * (test_route_keys_reject_only_the_json_pointer_characters). Do NOT add JSON
 * Pointer escaping here: WorkflowRoom.applyPatchToObject does not unescape, so
 * escaping on this side alone would make the two appliers write different keys.
 */
function branchTargetPatches(
  configKey: string,
  nodeId: string,
  sourceHandle: string,
  target: string | null,
  usesExpressionBranches: boolean
): WorkflowOperation[] {
  const base = `/config/${configKey}`;
  const patches: WorkflowOperation[] = [];

  patches.push({
    op: 'update_node',
    nodeId,
    patch: { op: 'add', path: `${base}/routes/${sourceHandle}`, value: target ?? '' },
  });

  if (sourceHandle === 'default') {
    patches.push({
      op: 'update_node',
      nodeId,
      patch: { op: 'add', path: `${base}/default_target`, value: target },
    });
  } else if (usesExpressionBranches && sourceHandle.startsWith('condition_')) {
    // condition_1 -> index 0, condition_2 -> index 1, ...
    const conditionNum = parseInt(sourceHandle.replace('condition_', ''), 10);
    if (!isNaN(conditionNum) && conditionNum > 0) {
      patches.push({
        op: 'update_node',
        nodeId,
        patch: {
          op: 'add',
          path: `${base}/expression_branches/${conditionNum - 1}/target`,
          value: target ?? '',
        },
      });
    }
  }

  return patches;
}

/**
 * The state_schema description patch for a renamed node — emitted only when the
 * node actually has a state field.
 *
 * Unlike the optional-key cases elsewhere in this file, switching the op cannot
 * fix this one: what may be missing is the PARENT (`fields/{nodeId}`), and
 * `add` does not create intermediate objects any more than `replace` does.
 * `__start__` never gets a state field (handleNodeAdd skips it) and rows synced
 * from external sources can be missing them, so the fix is to not emit the patch
 * at all — otherwise an unresolvable path rejects the whole batch and the rename
 * takes its own node:update down with it.
 */
function stateFieldDescriptionPatches(
  room: NonNullable<ReturnType<typeof roomManager.getRoom>>,
  nodeId: string,
  name: unknown
): Operation[] {
  const fields = room.workflow?.state_schema?.fields;
  if (!fields || !(nodeId in fields)) return [];

  return [{
    op: 'add',
    path: `/workflow/state_schema/fields/${nodeId}/description`,
    value: `Output from ${name}`,
  }];
}

/**
 * Patches that wire (or clear) one end of an edge on a routing node.
 *
 * The single place that decides loop-vs-branch, so all four call sites
 * (edge:connect, edge:disconnect, and their batch twins) stay in agreement.
 */
function routingPatchesForHandle(
  room: NonNullable<ReturnType<typeof roomManager.getRoom>>,
  nodeId: string,
  handle: string,
  value: string | null
): WorkflowOperation[] {
  const loopPath = room.loopConfigPath(nodeId);
  if (loopPath) {
    const patch = loopFieldPatch(loopPath, nodeId, handle, value);
    return patch ? [patch] : [];
  }

  if (!room.isBranchRoutingNode(nodeId)) return [];

  const configKey = room.routingConfigKey(nodeId);
  if (!configKey) return [];

  return branchTargetPatches(
    configKey,
    nodeId,
    handle,
    value,
    room.usesExpressionBranchHandles(nodeId)
  );
}

export function handleEdgeDisconnect(socket: Socket, data: EdgeDisconnectEvent): void {
  const workflowId = socket.data.currentWorkflowId;
  if (!workflowId) {
    sendError(socket, 'not_in_workflow', 'Not in a workflow');
    return;
  }

  const room = roomManager.getRoom(workflowId);
  if (!room) {
    sendError(socket, 'room_not_found', 'Room not found');
    return;
  }

  if (!room.checkVersion(data.version)) {
    sendConflict(socket, data.version, room.version);
    return;
  }

  const { source, target, sourceHandle, targetHandle } = data.payload;

  const sourceLoopPath = room.loopConfigPath(source);
  const targetLoopPath = room.loopConfigPath(target);

  const edgeExists = room.hasEdge(source, target, sourceHandle, targetHandle);

  const patches: WorkflowOperation[] = [];

  if (edgeExists) {
    patches.push({
      op: 'remove_edge',
      edge: { source, target, sourceHandle, targetHandle },
    });
  } else {
    // Edge not found in array — only valid if it's an implicit loop config edge
    // (can happen when loop_config was set via config panel but explicit edge was never saved)
    const isImplicitLoopEdge = (sourceLoopPath && sourceHandle && getLoopConfigFieldForHandle(sourceHandle)) ||
      (targetLoopPath && targetHandle && getLoopConfigFieldForHandle(targetHandle));
    if (!isImplicitLoopEdge) {
      sendError(socket, 'edge_not_found', 'Edge not found');
      return;
    }
    logger.warn({ workflowId, source, target, sourceHandle, targetHandle }, 'Edge not in edges array, clearing loop config only');
  }

  // If the source routes, clear its loop_config field or its branch targets.
  if (sourceHandle) {
    patches.push(...routingPatchesForHandle(room, source, sourceHandle, null));
  }

  // If target is a loop node with a known targetHandle, clear that loop_config field
  if (targetLoopPath && targetHandle) {
    const patch = loopFieldPatch(targetLoopPath, target, targetHandle, null);
    if (patch) patches.push(patch);
  }

  const result = room.applyWorkflowPatches(socket.data.userId, patches);

  if (!result.success) {
    sendError(socket, result.error || 'patch_failed', 'Failed to disconnect edge');
    return;
  }

  sendAck(socket, result.version);

  room.broadcast('edge:disconnected', {
    type: 'edge:disconnected',
    workflowId,
    version: result.version,
    userId: socket.data.userId,
    payload: { source, target, sourceHandle, targetHandle },
  }, socket.data.userId);

  logger.debug({ workflowId, source, target, sourceHandle, targetHandle, userId: socket.data.userId }, 'Edge disconnected');
}

// ============ WORKFLOW HANDLERS ============

export async function handleInputParamsUpdate(socket: Socket, data: InputParamsUpdateEvent): Promise<void> {
  const workflowId = socket.data.currentWorkflowId;
  if (!workflowId) {
    sendError(socket, 'not_in_workflow', 'Not in a workflow');
    return;
  }

  const room = roomManager.getRoom(workflowId);
  if (!room) {
    sendError(socket, 'room_not_found', 'Room not found');
    return;
  }

  if (!room.checkVersion(data.version)) {
    sendConflict(socket, data.version, room.version);
    return;
  }

  const { inputParameters } = data.payload;

  // 1. Update input column in DB directly (not via workflow_schema patches)
  const inputResult = await updateInput(
    workflowId,
    socket.data.userId,
    inputParameters,
    data.version
  );

  if (!inputResult.success) {
    sendError(socket, inputResult.error || 'update_failed', 'Failed to update input parameters');
    return;
  }

  // 2. Update in-memory input and sync version
  room.updateInput(inputParameters);
  room.setVersion(inputResult.newVersion);  // Sync room version with DB

  // 3. Build state_schema patches (these go to workflow_schema)
  const patches: Operation[] = [];
  const fullSchema = room.fullSchema;
  if (fullSchema) {
    // Remove old input params from state_schema
    const currentInput = (fullSchema.input || {}) as Record<string, unknown>;
    for (const key of Object.keys(currentInput)) {
      if (!(key in inputParameters)) {
        patches.push({
          op: 'remove',
          path: `/workflow/state_schema/fields/${key}`,
        });
      }
    }

    // Add/update input params in state_schema
    for (const [key, param] of Object.entries(inputParameters)) {
      patches.push({
        op: 'add',
        path: `/workflow/state_schema/fields/${key}`,
        value: {
          type: param.type,
          description: `Input parameter: ${key}`,
          required: true,
        },
      });
    }
  }

  // 4. Apply state_schema patches if any
  if (patches.length > 0) {
    room.applyWorkflowPatches(socket.data.userId, patches);
  }

  sendAck(socket, room.version);

  room.broadcast('input-params:updated', {
    type: 'input-params:updated',
    workflowId,
    version: room.version,
    userId: socket.data.userId,
    userName: socket.data.userName,
    payload: { inputParameters },
  }, socket.data.userId);

  logger.debug({ workflowId, inputParameters, userId: socket.data.userId }, 'Input parameters updated');
}

export function handleWorkflowMetadataUpdate(socket: Socket, data: WorkflowMetadataUpdateEvent): void {
  const workflowId = socket.data.currentWorkflowId;
  if (!workflowId) {
    sendError(socket, 'not_in_workflow', 'Not in a workflow');
    return;
  }

  const room = roomManager.getRoom(workflowId);
  if (!room) {
    sendError(socket, 'room_not_found', 'Room not found');
    return;
  }

  if (!room.checkVersion(data.version)) {
    sendConflict(socket, data.version, room.version);
    return;
  }

  const { name, description, version, tags } = data.payload;

  const patches: Operation[] = [];

  // `add`, not `replace`: metadata.description is Optional[str] = None server-side
  // and version/tags carry defaults, so any of them can be missing from a stored
  // row — and `replace` against a missing key rejects the whole batch. See the
  // note above `applyPatches` in services/workflowService.ts.
  if (name !== undefined) {
    patches.push({ op: 'add', path: '/workflow/metadata/name', value: name });
  }
  if (description !== undefined) {
    patches.push({ op: 'add', path: '/workflow/metadata/description', value: description });
  }
  if (version !== undefined) {
    patches.push({ op: 'add', path: '/workflow/metadata/version', value: version });
  }
  if (tags !== undefined) {
    patches.push({ op: 'add', path: '/workflow/metadata/tags', value: tags });
  }

  if (patches.length === 0) {
    sendAck(socket, room.version);
    return;
  }

  const result = room.applyWorkflowPatches(socket.data.userId, patches);

  if (!result.success) {
    sendError(socket, result.error || 'patch_failed', 'Failed to update workflow metadata');
    return;
  }

  sendAck(socket, result.version);

  room.broadcast('workflow:metadata-updated', {
    type: 'workflow:metadata-updated',
    workflowId,
    version: result.version,
    userId: socket.data.userId,
    userName: socket.data.userName,
    payload: { name, description, version, tags },
  }, socket.data.userId);

  logger.debug({ workflowId, metadata: data.payload, userId: socket.data.userId }, 'Workflow metadata updated');
}

// ============ BATCH HANDLER ============

export function handleBatch(socket: Socket, data: BatchOperationEvent): void {
  const workflowId = socket.data.currentWorkflowId;
  if (!workflowId) {
    sendError(socket, 'not_in_workflow', 'Not in a workflow');
    return;
  }

  const room = roomManager.getRoom(workflowId);
  if (!room) {
    sendError(socket, 'room_not_found', 'Room not found');
    return;
  }

  if (!room.checkVersion(data.version)) {
    sendConflict(socket, data.version, room.version);
    return;
  }

  const { operations } = data.payload;

  const allPatches: WorkflowOperation[] = [];

  // Preserve the client's operation order. Identity resolution happens for
  // each operation against the row-locked document at persistence time.
  for (const op of operations) {
    const patches = operationToPatches(room, op);
    allPatches.push(...patches);
  }

  if (allPatches.length === 0) {
    sendAck(socket, room.version);
    return;
  }

  const result = room.applyWorkflowPatches(socket.data.userId, allPatches);

  if (!result.success) {
    sendError(socket, result.error || 'batch_failed', 'Failed to apply batch operations');
    return;
  }

  sendAck(socket, result.version);

  // Broadcast individual events for each operation
  for (const op of operations) {
    broadcastOperation(room, socket, op, result.version);
  }

  logger.debug({ workflowId, operationCount: operations.length, userId: socket.data.userId }, 'Batch operations applied');
}

// Helper function to convert operation to patches
function operationToPatches(room: ReturnType<typeof roomManager.getRoom>, op: WorkflowEvent): WorkflowOperation[] {
  if (!room) return [];

  const patches: WorkflowOperation[] = [];

  switch (op.type) {
    case 'node:add': {
      const { node } = op.payload;
      // Normalize node config structure
      const normalizedNode = normalizeNodeConfig(node);
      patches.push({ op: 'add_node', nodeId: normalizedNode.id, node: normalizedNode });
      if (normalizedNode.id !== '__start__') {
        const field = createNodeStateField(normalizedNode);
        patches.push({ op: 'add', path: `/workflow/state_schema/fields/${normalizedNode.id}`, value: field });
      }
      break;
    }

    case 'node:delete': {
      const { nodeId } = op.payload;
      patches.push(...room.getRoutingCleanupPatches(nodeId));
      patches.push(...room.getContainerMembershipCleanupPatches(nodeId));
      patches.push({ op: 'remove_node_edges', nodeId });
      patches.push({ op: 'remove_node', nodeId });
      if (room.workflow?.state_schema?.fields && nodeId in room.workflow.state_schema.fields) {
        patches.push({ op: 'remove', path: `/workflow/state_schema/fields/${nodeId}` });
      }
      break;
    }

    case 'node:update': {
      const { nodeId, updates } = op.payload;
      const node = room.getNode(nodeId);
      const normalizedUpdates = node
        ? normalizeNodeUpdates(updates as Record<string, unknown>, node.type)
        : updates;

      // `add` for the same reason as handleNodeUpdate above.
      if (normalizedUpdates.name !== undefined) {
        patches.push({ op: 'update_node', nodeId, patch: { op: 'add', path: '/name', value: normalizedUpdates.name } });
        patches.push(...stateFieldDescriptionPatches(room, nodeId, normalizedUpdates.name));
      }
      if (normalizedUpdates.description !== undefined) {
        patches.push({ op: 'update_node', nodeId, patch: { op: 'add', path: '/description', value: normalizedUpdates.description } });
      }
      if (normalizedUpdates.enabled !== undefined) {
        patches.push({ op: 'update_node', nodeId, patch: { op: 'add', path: '/enabled', value: normalizedUpdates.enabled } });
      }
      if (normalizedUpdates.config !== undefined) {
        patches.push({ op: 'update_node', nodeId, patch: { op: 'add', path: '/config', value: normalizedUpdates.config } });
      }
      // Same root-level fields as the direct handler, and for the same reason: unlisted keys are
      // routed into `config`, and a `parent_id` there is membership the backend never sees.
      for (const field of ['parent_id', 'port_orientation', 'render_height', 'x', 'y'] as const) {
        if (normalizedUpdates[field] !== undefined) {
          patches.push({
            op: 'update_node',
            nodeId,
            patch: { op: 'add', path: `/${field}`, value: normalizedUpdates[field] },
          });
        }
      }
      break;
    }

    case 'node:move': {
      const { nodeId, position } = op.payload;
      return buildMovePatches(nodeId, position);
    }

    case 'nodes:move': {
      return op.payload.moves.flatMap((move) =>
        buildMovePatches(move.nodeId, move.position)
      );
    }

    case 'node:duplicate': {
      const { sourceNodeId, newNode } = op.payload;
      const sourceNode = room.getNode(sourceNodeId);
      if (sourceNode) {
        // Normalize duplicated node config
        const duplicatedNode = normalizeNodeConfig({
          ...JSON.parse(JSON.stringify(sourceNode)),
          id: newNode.id,
          name: newNode.name,
          x: newNode.x,
          y: newNode.y,
        });
        patches.push({ op: 'add_node', nodeId: duplicatedNode.id, node: duplicatedNode });
        const field = createNodeStateField(duplicatedNode);
        patches.push({ op: 'add', path: `/workflow/state_schema/fields/${duplicatedNode.id}`, value: field });
      }
      break;
    }

    case 'node:toggle-enabled': {
      const { nodeId, enabled } = op.payload;
      patches.push({ op: 'update_node', nodeId, patch: { op: 'add', path: '/enabled', value: enabled } });
      break;
    }

    case 'edge:connect': {
      const { source, target, sourceHandle, targetHandle } = op.payload;
      const edge: EdgeSchema = { source, target };
      if (sourceHandle !== undefined) edge.sourceHandle = sourceHandle;
      if (targetHandle !== undefined) edge.targetHandle = targetHandle;
      patches.push({ op: 'add_edge', edge });
      if (sourceHandle) {
        patches.push(...routingPatchesForHandle(room, source, sourceHandle, target));
      }
      const targetLoopPath = room.loopConfigPath(target);
      if (targetLoopPath && targetHandle) {
        const patch = loopFieldPatch(targetLoopPath, target, targetHandle, source);
        if (patch) patches.push(patch);
      }
      break;
    }

    case 'edge:disconnect': {
      const { source, target, sourceHandle, targetHandle } = op.payload;
      if (room.hasEdge(source, target, sourceHandle, targetHandle)) {
        patches.push({ op: 'remove_edge', edge: { source, target, sourceHandle, targetHandle } });
        if (sourceHandle) {
          patches.push(...routingPatchesForHandle(room, source, sourceHandle, null));
        }
        const targetLoopPath = room.loopConfigPath(target);
        if (targetLoopPath && targetHandle) {
          const patch = loopFieldPatch(targetLoopPath, target, targetHandle, null);
          if (patch) patches.push(patch);
        }
      }
      break;
    }

    case 'input-params:update': {
      // Input updates go to separate 'input' column, not workflow_schema
      // Batch operations don't support input updates - use individual event instead
      logger.warn('input-params:update in batch is not supported, use individual event');
      break;
    }

    case 'workflow:metadata-update': {
      const { name, description, version, tags } = op.payload;
      // `add` for the same reason as handleWorkflowMetadataUpdate above.
      if (name !== undefined) patches.push({ op: 'add', path: '/workflow/metadata/name', value: name });
      if (description !== undefined) patches.push({ op: 'add', path: '/workflow/metadata/description', value: description });
      if (version !== undefined) patches.push({ op: 'add', path: '/workflow/metadata/version', value: version });
      if (tags !== undefined) patches.push({ op: 'add', path: '/workflow/metadata/tags', value: tags });
      break;
    }
  }

  return patches;
}

// ============ EXTERNAL SYNC HANDLER ============

/**
 * Handle external workflow sync events from composer or other external sources.
 *
 * Two modes:
 * 1. With workflow data (performant): Uses provided data directly, no DB fetch
 * 2. Without workflow data (fallback): Fetches from DB
 */
export async function handleWorkflowExternalSync(
  socket: Socket,
  data: WorkflowExternalSyncEvent
): Promise<void> {
  const { workflowId, source, editVersion, changesMade, editedBy, workflow: providedWorkflow, input: providedInput } = data;

  // Resolve the input bag from the event. Prefer a nested `workflow.input`
  // (defensive — current type does not declare it, but tolerate it if a
  // composer ever embeds it there) and fall back to the top-level `input`
  // field. Stays undefined when neither was provided so the broadcast can
  // signal "input unchanged" to receivers.
  const incomingInput = (providedWorkflow as { input?: Record<string, unknown> } | undefined)?.input
    ?? providedInput;

  logger.info({
    workflowId,
    source,
    editVersion,
    hasDirectData: !!providedWorkflow,
    hasInput: incomingInput !== undefined,
    userId: socket.data.userId,
  }, 'External sync event received');

  // Get the room for this workflow
  const room = roomManager.getRoom(workflowId);
  if (!room) {
    // No active room means no one is currently viewing this workflow
    logger.debug({ workflowId }, 'No active room for external sync');
    return;
  }

  try {
    let workflowData: {
      nodes: NodeSchema[];
      edges: EdgeSchema[];
      metadata: FullWorkflowSchema['workflow']['metadata'];
      state_schema: FullWorkflowSchema['workflow']['state_schema'];
      start_position?: { x: number; y: number };
    };
    let finalVersion = editVersion;

    // Mode 1: Direct workflow data provided (performant - no DB fetch)
    if (providedWorkflow) {
      // NOTE: Do NOT normalize nodes here. The Python backend stores nodes
      // with type-specific config at root level (e.g. node.llm_config).
      // normalizeWorkflowNodes() wraps these inside node.config.llm_config,
      // creating a format mismatch. When patches are later flushed to DB,
      // this mismatch produces duplicate nodes — one in each format.
      // Keep the DB format as-is for external sync.
      workflowData = {
        nodes: providedWorkflow.nodes as NodeSchema[],
        edges: providedWorkflow.edges,
        metadata: (providedWorkflow.metadata || room.workflow?.metadata || {
          name: '', description: '', version: '1.0.0', tags: []
        }) as FullWorkflowSchema['workflow']['metadata'],
        state_schema: (providedWorkflow.state_schema || room.workflow?.state_schema || {
          fields: {}
        }) as FullWorkflowSchema['workflow']['state_schema'],
        // Preserve START position: take the composer's value if it sent one,
        // else keep whatever the room already has (e.g. a user's live drag).
        start_position: providedWorkflow.start_position ?? room.workflow?.start_position,
      };

      logger.debug({
        workflowId,
        nodeCount: workflowData.nodes.length,
        edgeCount: workflowData.edges.length,
      }, 'Using direct workflow data (no DB fetch)');
    }
    // Mode 2: Fallback - fetch from DB
    else {
      const workflow = await getWorkflow(workflowId);
      if (!workflow) {
        logger.warn({ workflowId }, 'Workflow not found for external sync');
        return;
      }

      const dbSchema = workflow.workflowSchema as Record<string, unknown>;
      // NOTE: Do NOT normalize — keep DB format as-is (see Mode 1 comment).
      workflowData = {
        nodes: (dbSchema.nodes || []) as NodeSchema[],
        edges: (dbSchema.edges || []) as EdgeSchema[],
        state_schema: dbSchema.state_schema as FullWorkflowSchema['workflow']['state_schema'],
        metadata: (dbSchema.metadata || { name: '', description: '', version: '1.0.0', tags: [] }) as FullWorkflowSchema['workflow']['metadata'],
        // start_position is flat/top-level on the persisted schema (preserved by
        // normalizeSchemaToFlat); carry it through so a composer write reaches
        // live canvases instead of being dropped on the room rebuild.
        start_position: dbSchema.start_position as { x: number; y: number } | undefined,
      };
      finalVersion = workflow.editVersion;

      logger.debug({ workflowId }, 'Fetched workflow from DB (fallback mode)');
    }

    // Build FullWorkflowSchema - preserve existing input/config/stream from room
    const currentSchema = room.fullSchema;
    const updatedFullSchema: FullWorkflowSchema = {
      input: incomingInput ?? currentSchema?.input ?? {},
      config: currentSchema?.config || {},
      stream: currentSchema?.stream || {},
      workflow: {
        ...workflowData,
        input_parameters: currentSchema?.workflow?.input_parameters,
        // Defense in depth: if neither the payload nor the DB carried a
        // start_position, keep the room's current one rather than dropping it.
        start_position: workflowData.start_position ?? currentSchema?.workflow?.start_position,
      },
    };

    // Update room's in-memory schema and version
    room.setFullSchema(updatedFullSchema);
    room.setVersion(finalVersion);

    // During composer execution, activate the lock to prevent frontend
    // echo patches from being flushed to DB (which creates ghost commits).
    // The lock auto-clears after 15s of inactivity as a safety net.
    if (source === 'composer') {
      room.setComposerActive(true);
    }

    logger.info({
      workflowId,
      newVersion: finalVersion,
      source,
      nodeCount: workflowData.nodes.length,
      mode: providedWorkflow ? 'direct' : 'db-fetch',
    }, 'Room schema updated from external sync');

    // Broadcast to ALL users in the room (including the sender)
    room.broadcast('workflow:external-updated', {
      workflowId,
      version: finalVersion,
      source,
      workflow: updatedFullSchema.workflow as unknown as Record<string, unknown>,
      input: incomingInput,
      changesMade,
      editedBy: editedBy ? {
        userId: editedBy,
        userName: undefined,
      } : undefined,
      timestamp: new Date().toISOString(),
    });

  } catch (err) {
    logger.error({ err, workflowId, source }, 'Failed to handle external sync');
    sendError(socket, 'external_sync_failed', 'Failed to sync external changes');
  }
}

// Helper function to broadcast operation
function broadcastOperation(
  room: NonNullable<ReturnType<typeof roomManager.getRoom>>,
  socket: Socket,
  op: WorkflowEvent,
  version: number
): void {
  const workflowId = socket.data.currentWorkflowId!;
  const userId = socket.data.userId;
  const userName = socket.data.userName;

  switch (op.type) {
    case 'node:add':
      room.broadcast('node:added', {
        type: 'node:added',
        workflowId,
        version,
        userId,
        userName,
        payload: op.payload,
      }, userId);
      break;

    case 'node:delete':
      room.broadcast('node:deleted', {
        type: 'node:deleted',
        workflowId,
        version,
        userId,
        userName,
        payload: { nodeId: op.payload.nodeId, deletedEdges: [] },
      }, userId);
      break;

    case 'node:update':
      room.broadcast('node:updated', {
        type: 'node:updated',
        workflowId,
        version,
        userId,
        userName,
        payload: op.payload,
      }, userId);
      break;

    case 'node:move':
      room.broadcast('node:moved', {
        type: 'node:moved',
        workflowId,
        version,
        userId,
        payload: op.payload,
      }, userId);
      break;

    case 'nodes:move':
      room.broadcast('nodes:moved', {
        type: 'nodes:moved',
        workflowId,
        version,
        userId,
        payload: op.payload,
      }, userId);
      break;

    case 'node:duplicate': {
      const sourceNode = room.getNode(op.payload.sourceNodeId);
      if (sourceNode) {
        // Normalize duplicated node config
        const duplicatedNode = normalizeNodeConfig({
          ...JSON.parse(JSON.stringify(sourceNode)),
          id: op.payload.newNode.id,
          name: op.payload.newNode.name,
          x: op.payload.newNode.x,
          y: op.payload.newNode.y,
        });
        room.broadcast('node:duplicated', {
          type: 'node:duplicated',
          workflowId,
          version,
          userId,
          userName,
          payload: { sourceNodeId: op.payload.sourceNodeId, newNode: duplicatedNode },
        }, userId);
      }
      break;
    }

    case 'node:toggle-enabled':
      room.broadcast('node:updated', {
        type: 'node:updated',
        workflowId,
        version,
        userId,
        userName,
        payload: { nodeId: op.payload.nodeId, updates: { enabled: op.payload.enabled } },
      }, userId);
      break;

    case 'edge:connect':
      room.broadcast('edge:connected', {
        type: 'edge:connected',
        workflowId,
        version,
        userId,
        userName,
        payload: { edge: op.payload },
      }, userId);
      break;

    case 'edge:disconnect':
      room.broadcast('edge:disconnected', {
        type: 'edge:disconnected',
        workflowId,
        version,
        userId,
        payload: op.payload,
      }, userId);
      break;

    case 'input-params:update':
      room.broadcast('input-params:updated', {
        type: 'input-params:updated',
        workflowId,
        version,
        userId,
        userName,
        payload: op.payload,
      }, userId);
      break;

    case 'workflow:metadata-update':
      room.broadcast('workflow:metadata-updated', {
        type: 'workflow:metadata-updated',
        workflowId,
        version,
        userId,
        userName,
        payload: op.payload,
      }, userId);
      break;
  }
}
