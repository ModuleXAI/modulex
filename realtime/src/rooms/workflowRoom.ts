import type { Server, Socket, UserPresence, PresencePayload, NodeSchema, EdgeSchema } from '../types/socket.js';
import type { RoomUser, PendingPatch, WorkflowRoomState, WorkflowSchema, FullWorkflowSchema } from './types.js';
import {
  applyPatches,
  isIdAddressedOperation,
  type EdgeIdentity,
  type IdAddressedOperation,
  type Operation,
  type WorkflowOperation,
} from '../services/workflowService.js';
import { getConfigKeyForType, getRoutingConfigKeyForType, isRoutingConfigKey } from '../utils/nodeNormalizer.js';
import { logger } from '../utils/logger.js';

export class WorkflowRoom {
  private state: WorkflowRoomState;
  private io: Server;
  private saveTimer: NodeJS.Timeout | null = null;
  private saveInterval = 2000; // 2 seconds
  private composerActive = false;
  private composerTimer: NodeJS.Timeout | null = null;
  private static readonly COMPOSER_LOCK_TIMEOUT = 15_000; // 15 seconds

  constructor(
    io: Server,
    workflowId: string,
    organizationId: string,
    initialVersion: number,
    initialFullSchema?: FullWorkflowSchema
  ) {
    this.io = io;
    this.state = {
      workflowId,
      organizationId,
      currentVersion: initialVersion,
      fullSchema: initialFullSchema || null,
      users: new Map(),
      nodeLocks: new Map(),
      pendingPatches: [],
      lastSavedAt: null,
      createdAt: new Date(),
    };

    this.startSaveTimer();
  }

  get roomName(): string {
    return `workflow:${this.state.workflowId}`;
  }

  get userCount(): number {
    return this.state.users.size;
  }

  get version(): number {
    return this.state.currentVersion;
  }

  // Set version directly (for syncing after direct DB updates)
  setVersion(version: number): void {
    this.state.currentVersion = version;
  }

  /**
   * Set composer active state.
   * While active, echo patches from frontend are discarded (not persisted to DB)
   * to prevent ghost commits during composer agent execution.
   */
  setComposerActive(active: boolean): void {
    this.composerActive = active;

    // Clear any existing timer
    if (this.composerTimer) {
      clearTimeout(this.composerTimer);
      this.composerTimer = null;
    }

    if (active) {
      // Clear stale pending patches — DB already has the correct state
      this.state.pendingPatches = [];

      // Auto-clear after timeout (safety net)
      this.composerTimer = setTimeout(() => {
        this.composerActive = false;
        this.composerTimer = null;
        logger.info({ workflowId: this.state.workflowId }, 'Composer lock auto-cleared');
      }, WorkflowRoom.COMPOSER_LOCK_TIMEOUT);
    }
  }

  get isComposerActive(): boolean {
    return this.composerActive;
  }

  get workflowId(): string {
    return this.state.workflowId;
  }

  // Inner workflow (nodes, edges, state_schema, metadata)
  get workflow(): WorkflowSchema | null {
    return this.state.fullSchema?.workflow || null;
  }

  // Full schema (input, config, stream, workflow)
  get fullSchema(): FullWorkflowSchema | null {
    return this.state.fullSchema;
  }

  // ============ Workflow State Management ============

  setFullSchema(fullSchema: FullWorkflowSchema): void {
    this.state.fullSchema = fullSchema;
  }

  // Update input in memory (for input column updates)
  updateInput(input: Record<string, unknown>): void {
    if (this.state.fullSchema) {
      this.state.fullSchema = {
        ...this.state.fullSchema,
        input,
      };
    }
  }

  // ============ Node Helpers ============

  getNode(nodeId: string): NodeSchema | undefined {
    if (!this.state.fullSchema?.workflow?.nodes) return undefined;
    return this.state.fullSchema.workflow.nodes.find((n) => n.id === nodeId);
  }

  /**
   * The config key that holds a node's routing configuration.
   *
   * Pre-split nodes keep `conditional_config`; the three replacement types each
   * have their own key. Every JSON-Patch path that touches routing must be built
   * from this, never from a hardcoded 'conditional_config' — a hardcoded path
   * against a migrated node resolves to nothing and poisons the whole save batch
   * (fast-json-patch runs with validate=true in workflowService.applyPatches).
   *
   * Returns null for node types that do not route.
   */
  routingConfigKey(nodeId: string): string | null {
    return getRoutingConfigKeyForType(this.getNode(nodeId)?.type);
  }

  /**
   * Path segment (relative to `node.config`) under which a loop node's
   * body_target / body_end / exit_target live.
   *
   * ⚠️ The two shapes differ in DEPTH, not just in key name:
   *   type 'loop'        -> config/loop_config/body_target
   *   type 'conditional' -> config/conditional_config/loop_config/body_target
   * The new `loop_config` IS the LoopConfig object; the legacy one wrapped it.
   *
   * Returns null when the node is not a loop in either shape.
   */
  loopConfigPath(nodeId: string): string | null {
    const node = this.getNode(nodeId);
    if (node?.type === 'loop') return 'loop_config';
    if (this.isLoopNode(nodeId)) return 'conditional_config/loop_config';
    return null;
  }

  /**
   * Does this node route through named branch handles (condition_N / route keys
   * / default)?
   *
   * True for if_else and llm_router, and for a legacy conditional that is not
   * the loop variant. FALSE for loop, which wires through loop_config instead.
   */
  isBranchRoutingNode(nodeId: string): boolean {
    const node = this.getNode(nodeId);
    if (!node) return false;
    if (node.type === 'if_else' || node.type === 'llm_router') return true;
    // Legacy: a pre-split conditional is a branch node unless it is the loop variant.
    return node.type === 'conditional' && !this.isLoopNode(nodeId);
  }

  /**
   * Does a `condition_N` source handle on this node address
   * expression_branches[N-1].target?
   *
   * True for if_else, and for the legacy conditional type whose expression
   * variant IS if_else (removing it there would change what we write for every
   * existing branch workflow).
   *
   * ⚠️ Deliberately FALSE for llm_router: there the handle id IS a user-editable
   * route key, so a route a user named `condition_3` must land in
   * routes['condition_3'] and must never be parsed into a non-existent
   * expression_branches[2].
   */
  usesExpressionBranchHandles(nodeId: string): boolean {
    const type = this.getNode(nodeId)?.type;
    return type === 'if_else' || type === 'conditional';
  }

  /**
   * Check if a node is a loop node, in either the new or the legacy shape.
   */
  isLoopNode(nodeId: string): boolean {
    const node = this.getNode(nodeId);
    if (node?.type === 'loop') return true;
    if (node?.type !== 'conditional') return false;
    const condConfig = node.config?.conditional_config as Record<string, unknown> | undefined;
    return condConfig?.condition_type === 'loop';
  }

  /**
   * Get the loop config from a loop node.
   *
   * ⚠️ The depth differs per shape — see loopConfigPath().
   */
  getLoopConfig(nodeId: string): Record<string, unknown> | null {
    const node = this.getNode(nodeId);
    if (node?.type === 'loop') {
      // New shape: loop_config IS the LoopConfig, not a wrapper around one.
      return (node.config?.loop_config as Record<string, unknown>) || null;
    }
    if (node?.type !== 'conditional') return null;
    const condConfig = node.config?.conditional_config as Record<string, unknown> | undefined;
    if (condConfig?.condition_type !== 'loop') return null;
    return (condConfig?.loop_config as Record<string, unknown>) || null;
  }

  // ============ Edge Helpers ============

  hasEdge(source: string, target: string, sourceHandle?: string, targetHandle?: string): boolean {
    if (!this.state.fullSchema?.workflow?.edges) return false;
    return this.state.fullSchema.workflow.edges.some((e) => {
      if (!e.source || e.source !== source || e.target !== target) return false;
      if (sourceHandle !== undefined && e.sourceHandle !== sourceHandle) return false;
      if (targetHandle !== undefined && e.targetHandle !== targetHandle) return false;
      return true;
    });
  }

  /**
   * Clear every routing reference to a node that is being deleted, across all
   * four routing types.
   *
   * Each patch is emitted only when the value currently stored in the room's
   * schema equals the deleted id. The ops are nevertheless `add`, not `replace`
   * (see the note on unresolvable paths above `applyPatches` in
   * services/workflowService.ts): the room's copy can legitimately disagree with
   * the row it is derived from — that is the whole §6.1 stale-room story — and a
   * `replace` against a key the row happens to lack would reject the batch, node
   * removal included. `add` on an object member is create-or-overwrite, so the
   * resulting document is identical whenever the key exists.
   *
   *   if_else    routes/{key} -> '', expression_branches/{i}/target -> '', default_target -> null
   *   llm_router routes/{key} -> '', default_target -> null
   *   loop       loop_config/{body_target -> '', body_end -> null, exit_target -> ''}
   *   conditional (legacy) the same, nested under conditional_config
   */
  getRoutingCleanupPatches(deletedNodeId: string): WorkflowOperation[] {
    const nodes = this.state.fullSchema?.workflow?.nodes;
    if (!nodes) return [];

    const patches: WorkflowOperation[] = [];

    nodes.forEach((node) => {
      const configKey = getRoutingConfigKeyForType(node.type);
      if (!configKey) return;

      const routingConfig = node.config?.[configKey] as Record<string, unknown> | undefined;

      // Branch routing fields. A `loop` node has none of these; a legacy
      // conditional is still swept for `routes` whatever its condition_type,
      // exactly as before the split.
      if (node.type !== 'loop' && routingConfig) {
        const base = `/config/${configKey}`;

        const routes = routingConfig.routes as Record<string, string> | undefined;
        if (routes) {
          for (const [key, target] of Object.entries(routes)) {
            if (target === deletedNodeId) {
              patches.push({
                op: 'update_node',
                nodeId: node.id,
                patch: { op: 'add', path: `${base}/routes/${key}`, value: '' },
              });
            }
          }
        }

        // expression_branches[i].target and default_target were not cleaned
        // before the split, so a deleted node stayed referenced as a routing
        // target that no longer exists.
        const branches = routingConfig.expression_branches;
        if (Array.isArray(branches)) {
          branches.forEach((branch, branchIdx) => {
            if ((branch as Record<string, unknown> | null)?.target === deletedNodeId) {
              patches.push({
                op: 'update_node',
                nodeId: node.id,
                patch: {
                  op: 'add',
                  path: `${base}/expression_branches/${branchIdx}/target`,
                  value: '',
                },
              });
            }
          });
        }

        if (routingConfig.default_target === deletedNodeId) {
          patches.push({
            op: 'update_node',
            nodeId: node.id,
            patch: { op: 'add', path: `${base}/default_target`, value: null },
          });
        }
      }

      // Loop wiring — one segment shallower for type 'loop' than for the
      // legacy conditional loop variant.
      const loopSegment = this.loopConfigPath(node.id);
      const loopConfig = loopSegment ? this.getLoopConfig(node.id) : null;
      if (loopSegment && loopConfig) {
        const loopBase = `/config/${loopSegment}`;

        if (loopConfig.body_target === deletedNodeId) {
          patches.push({
            op: 'update_node',
            nodeId: node.id,
            patch: { op: 'add', path: `${loopBase}/body_target`, value: '' },
          });
        }
        if (loopConfig.body_end === deletedNodeId) {
          patches.push({
            op: 'update_node',
            nodeId: node.id,
            patch: { op: 'add', path: `${loopBase}/body_end`, value: null },
          });
        }
        if (loopConfig.exit_target === deletedNodeId) {
          patches.push({
            op: 'update_node',
            nodeId: node.id,
            patch: { op: 'add', path: `${loopBase}/exit_target`, value: '' },
          });
        }
      }
    });

    return patches;
  }

  /**
   * Clear explicit container membership for every member of a deleted node.
   *
   * Membership is represented only by `parent_id`; this helper intentionally never derives
   * structural edges — the container-to-body and body-to-container edges are the backend's to
   * compute, and a hand-made one changes what runs.
   *
   * No check that the deleted node was a container. A `parent_id` pointing at a node that is
   * being removed dangles whatever that node's type was, and leaving it behind makes the backend
   * report one error per orphan for a deletion the user made somewhere else entirely.
   */
  getContainerMembershipCleanupPatches(deletedNodeId: string): WorkflowOperation[] {
    const nodes = this.state.fullSchema?.workflow?.nodes;
    if (!nodes) return [];

    return nodes.flatMap((node) =>
      node.parent_id === deletedNodeId
        ? [{
            op: 'update_node' as const,
            nodeId: node.id,
            patch: { op: 'add' as const, path: '/parent_id', value: null },
          }]
        : []
    );
  }

  // ============ Version & Patch Management ============

  // Version tolerance for rapid operations from same user
  // Allows up to VERSION_TOLERANCE behind to handle race conditions
  private static readonly VERSION_TOLERANCE = 20;

  checkVersion(clientVersion: number): boolean {
    // Allow operations if client is within tolerance range
    // This handles race conditions when user sends multiple rapid operations
    // before receiving ack for previous ones
    return clientVersion >= this.state.currentVersion - WorkflowRoom.VERSION_TOLERANCE;
  }

  isVersionStale(clientVersion: number): boolean {
    // True if client is too far behind (should refresh)
    return clientVersion < this.state.currentVersion - WorkflowRoom.VERSION_TOLERANCE;
  }

  incrementVersion(): number {
    this.state.currentVersion++;
    return this.state.currentVersion;
  }

  /**
   * `/workflow/nodes/{index}/config/{someKey_config}` — the prefix every
   * per-type node config patch starts with. Group 1 is the node index, group 2
   * the config key the patch claims the node has.
   */
  private static readonly NODE_CONFIG_PATH = /^\/workflow\/nodes\/(\d+)\/config\/([^/]+_config)(?:\/|$)/;

  /**
   * Drop routing patches addressed to the wrong config key (§6.2 defence 1).
   *
   * An old client — or an old WS instance mid rolling-deploy — can emit
   * `/workflow/nodes/3/config/conditional_config/routes/condition_1` against a
   * node the backend migration has already rewritten to `if_else`. Left alone,
   * the two appliers disagree: applyPatchToObject auto-creates the missing
   * intermediate object and grafts a `conditional_config` back onto an
   * `if_else` node (so the client is ACKed and every peer is broadcast a hybrid
   * node), while the database applier runs with validate=true, throws, and
   * rejects the ENTIRE batch — including unrelated edits batched alongside it.
   *
   * Dropping the patch here keeps memory and database in agreement: the edit is
   * lost, loudly, instead of being applied in one place only.
   *
   * Deliberately conservative — a patch is dropped only when all of:
   *   - the path addresses a node's per-type config key,
   *   - that key is one of the four routing keys (so no non-routing node type
   *     can ever be affected by this guard),
   *   - the addressed node resolves in the room's schema (an index we cannot
   *     resolve, e.g. a node added earlier in this same batch, passes through),
   *   - and the node's actual config key differs.
   */
  private dropMismatchedRoutingPatches(
    patches: WorkflowOperation[]
  ): WorkflowOperation[] {
    const nodes = this.state.fullSchema?.workflow?.nodes;
    if (!nodes) return patches;

    return patches.filter((patch) => {
      if (isIdAddressedOperation(patch)) {
        if (patch.op !== 'update_node') return true;
        const match = /^\/config\/([^/]+_config)(?:\/|$)/.exec(patch.patch.path);
        if (!match || !isRoutingConfigKey(match[1])) return true;

        const node = nodes.find((candidate) => candidate.id === patch.nodeId);
        if (!node) return true;

        const actualConfigKey = getConfigKeyForType(node.type);
        if (!actualConfigKey || actualConfigKey === match[1]) return true;

        logger.warn({
          workflowId: this.state.workflowId,
          path: patch.patch.path,
          op: patch.op,
          nodeId: node.id,
          nodeType: node.type,
          pathConfigKey: match[1],
          actualConfigKey,
        }, 'Dropping routing patch addressed to the wrong config key (stale client or pre-migration server)');
        return false;
      }

      const match = WorkflowRoom.NODE_CONFIG_PATH.exec(patch.path);
      if (!match) return true;

      const pathConfigKey = match[2];
      if (!isRoutingConfigKey(pathConfigKey)) return true;

      const node = nodes[Number(match[1])];
      if (!node) return true;

      const actualConfigKey = getConfigKeyForType(node.type);
      if (!actualConfigKey || actualConfigKey === pathConfigKey) return true;

      logger.warn({
        workflowId: this.state.workflowId,
        path: patch.path,
        op: patch.op,
        nodeId: node.id,
        nodeType: node.type,
        pathConfigKey,
        actualConfigKey,
      }, 'Dropping routing patch addressed to the wrong config key (stale client or pre-migration server)');

      return false;
    });
  }

  applyWorkflowPatches(
    userId: string,
    incomingPatches: WorkflowOperation[]
  ): { success: boolean; version: number; error?: string } {
    const patches = this.dropMismatchedRoutingPatches(incomingPatches);
    const appliedOperations: WorkflowOperation[] = [];

    // Apply id-addressed operations directly to the in-memory document. Only
    // persistence translates ids to JSON-Patch indices, after the row lock.
    if (this.state.fullSchema) {
      try {
        const schemaCopy = structuredClone(this.state.fullSchema) as FullWorkflowSchema;
        for (const patch of patches) {
          if (isIdAddressedOperation(patch)) {
            if (this.applyIdOperationToSchema(schemaCopy, patch)) {
              appliedOperations.push(patch);
            }
          } else {
            this.applyPatchToObject(schemaCopy as unknown as Record<string, unknown>, patch);
            appliedOperations.push(patch);
          }
        }
        this.state.fullSchema = schemaCopy;
      } catch (err) {
        logger.error({ err, patches }, 'Failed to apply patches to in-memory schema');
        return { success: false, version: this.state.currentVersion, error: 'invalid_patch' };
      }
    } else {
      // Preserve the legacy behavior for a room whose snapshot has not been
      // hydrated yet: persistence can still resolve id operations under lock.
      appliedOperations.push(...patches);
    }

    // Increment version
    const newVersion = this.incrementVersion();

    // Update user activity
    const user = this.state.users.get(userId);
    if (user) {
      user.lastActivity = new Date();
    }

    // Queue for batched save. Nothing to queue if every patch was dropped by the
    // guard above — the version still moves so the sender stays in step.
    if (appliedOperations.length > 0) {
      this.state.pendingPatches.push({
        version: newVersion,
        userId,
        patches: appliedOperations,
        timestamp: new Date(),
      });
    }

    return { success: true, version: newVersion };
  }

  private edgeMatchesIdentity(edge: EdgeSchema, identity: EdgeIdentity): boolean {
    if (edge.source !== identity.source || edge.target !== identity.target) return false;
    if (
      identity.sourceHandle !== undefined &&
      edge.sourceHandle !== identity.sourceHandle
    ) return false;
    if (
      identity.targetHandle !== undefined &&
      edge.targetHandle !== identity.targetHandle
    ) return false;
    return true;
  }

  private applyIdOperationToSchema(
    schema: FullWorkflowSchema,
    operation: IdAddressedOperation
  ): boolean {
    const { nodes, edges } = schema.workflow;

    switch (operation.op) {
      case 'add_node':
        nodes.push(operation.node as NodeSchema);
        return true;

      case 'update_node': {
        const node = nodes.find((candidate) => candidate.id === operation.nodeId);
        if (!node) return false;
        this.applyPatchToObject(
          node as unknown as Record<string, unknown>,
          operation.patch
        );
        return true;
      }

      case 'remove_node': {
        const nodeIndex = nodes.findIndex((candidate) => candidate.id === operation.nodeId);
        if (nodeIndex === -1) return false;
        nodes.splice(nodeIndex, 1);
        return true;
      }

      case 'add_edge':
        edges.push(operation.edge as EdgeSchema);
        return true;

      case 'remove_edge': {
        const edgeIndex = edges.findIndex((edge) =>
          this.edgeMatchesIdentity(edge, operation.edge)
        );
        if (edgeIndex === -1) return false;
        edges.splice(edgeIndex, 1);
        return true;
      }

      case 'remove_node_edges': {
        const retainedEdges = edges.filter((edge) =>
          edge.source !== operation.nodeId && edge.target !== operation.nodeId
        );
        if (retainedEdges.length === edges.length) return false;
        schema.workflow.edges = retainedEdges;
        return true;
      }
    }
  }

  private applyPatchToObject(obj: Record<string, unknown>, patch: Operation): void {
    const pathParts = patch.path.split('/').filter(Boolean);
    let current: unknown = obj;

    // Navigate to parent object
    for (let i = 0; i < pathParts.length - 1; i++) {
      const key = pathParts[i];
      if (Array.isArray(current)) {
        const idx = parseInt(key, 10);
        if (idx < 0 || idx >= current.length) {
          // Path doesn't exist, skip this patch
          logger.warn({ path: patch.path, op: patch.op }, 'Skipping patch - path does not exist (array index out of bounds)');
          return;
        }
        current = current[idx];
      } else if (typeof current === 'object' && current !== null) {
        const obj = current as Record<string, unknown>;
        if (!(key in obj)) {
          // Path doesn't exist, skip this patch for remove operations
          if (patch.op === 'remove') {
            logger.warn({ path: patch.path }, 'Skipping remove patch - path does not exist');
            return;
          }
          // For add/replace, create intermediate objects
          obj[key] = {};
        }
        current = obj[key];
      } else {
        // Cannot navigate further
        logger.warn({ path: patch.path, op: patch.op }, 'Skipping patch - cannot navigate path');
        return;
      }
    }

    const lastKey = pathParts[pathParts.length - 1];

    if (Array.isArray(current)) {
      const idx = lastKey === '-' ? current.length : parseInt(lastKey, 10);
      if (patch.op === 'add') {
        if ((patch as { value?: unknown }).value === undefined) {
          logger.warn({ path: patch.path, op: patch.op }, 'Skipping patch - value is undefined');
          return;
        }
        current.splice(idx, 0, patch.value);
      } else if (patch.op === 'remove') {
        if (idx >= 0 && idx < current.length) {
          current.splice(idx, 1);
        } else {
          logger.warn({ path: patch.path, idx, length: current.length }, 'Skipping remove - index out of bounds');
        }
      } else if (patch.op === 'replace') {
        if (idx >= 0 && idx < current.length) {
          current[idx] = patch.value;
        }
      }
    } else if (typeof current === 'object' && current !== null) {
      const target = current as Record<string, unknown>;
      if (patch.op === 'add' || patch.op === 'replace') {
        if ((patch as { value?: unknown }).value === undefined) {
          logger.warn({ path: patch.path, op: patch.op }, 'Skipping patch - value is undefined');
          return;
        }
        target[lastKey] = patch.value;
      } else if (patch.op === 'remove') {
        if (lastKey in target) {
          delete target[lastKey];
        } else {
          logger.warn({ path: patch.path }, 'Skipping remove - key does not exist');
        }
      }
    }
  }

  // Legacy patch handler (for backwards compatibility)
  handlePatch(
    userId: string,
    clientVersion: number,
    patches: unknown[]
  ): { success: boolean; version?: number; error?: string } {
    if (!this.checkVersion(clientVersion)) {
      return {
        success: false,
        error: 'version_conflict',
        version: this.state.currentVersion,
      };
    }

    return this.applyWorkflowPatches(userId, patches as Operation[]);
  }

  // ============ User Management ============

  addUser(socket: Socket): void {
    const user: RoomUser = {
      id: socket.data.userId,
      name: socket.data.userName,
      email: socket.data.email,
      color: socket.data.color,
      cursorNodeId: null,
      lockedNodeId: null,
      isIdle: socket.data.isIdle || false,
      connectedAt: new Date(),
      lastActivity: new Date(),
    };

    this.state.users.set(socket.data.userId, user);
    socket.join(this.roomName);
    socket.data.currentWorkflowId = this.state.workflowId;

    logger.info({
      workflowId: this.state.workflowId,
      userId: user.id,
      userName: user.name,
    }, 'User joined room');

    // Broadcast presence to others
    this.broadcastPresence(socket.data.userId);
  }

  removeUser(userId: string): string[] {
    const user = this.state.users.get(userId);
    if (!user) return [];

    // Release locks
    const releasedLocks: string[] = [];
    for (const [nodeId, lockHolder] of this.state.nodeLocks) {
      if (lockHolder === userId) {
        this.state.nodeLocks.delete(nodeId);
        releasedLocks.push(nodeId);
      }
    }

    this.state.users.delete(userId);

    logger.info({
      workflowId: this.state.workflowId,
      userId,
      releasedLocks,
    }, 'User left room');

    // Broadcast presence to remaining users
    if (this.state.users.size > 0) {
      this.broadcastPresence();
    }

    return releasedLocks;
  }

  // ============ Cursor & Lock ============

  updateCursor(userId: string, nodeId: string | null): void {
    const user = this.state.users.get(userId);
    if (user) {
      user.cursorNodeId = nodeId;
      user.lastActivity = new Date();
      this.broadcastPresence(userId);
    }
  }

  setIdleState(userId: string, isIdle: boolean): void {
    const user = this.state.users.get(userId);
    if (user) {
      user.isIdle = isIdle;
      user.lastActivity = new Date();
    }
  }

  acquireLock(userId: string, nodeId: string): {
    success: boolean;
    lockedBy?: string;
    lockedByName?: string;
  } {
    const existingHolder = this.state.nodeLocks.get(nodeId);

    if (existingHolder && existingHolder !== userId) {
      const holder = this.state.users.get(existingHolder);
      return {
        success: false,
        lockedBy: existingHolder,
        lockedByName: holder?.name || 'Unknown',
      };
    }

    this.state.nodeLocks.set(nodeId, userId);

    const user = this.state.users.get(userId);
    if (user) {
      user.lockedNodeId = nodeId;
    }

    return { success: true };
  }

  releaseLock(userId: string, nodeId: string): boolean {
    const holder = this.state.nodeLocks.get(nodeId);

    if (holder !== userId) {
      return false;
    }

    this.state.nodeLocks.delete(nodeId);

    const user = this.state.users.get(userId);
    if (user) {
      user.lockedNodeId = null;
    }

    return true;
  }

  // ============ Presence ============

  getUsers(): UserPresence[] {
    return Array.from(this.state.users.values()).map((user) => ({
      userId: user.id,
      userName: user.name,
      email: user.email,
      color: user.color,
      cursor: user.cursorNodeId ? { nodeId: user.cursorNodeId } : null,
      lockedNodeId: user.lockedNodeId,
      isIdle: user.isIdle,
      connectedAt: user.connectedAt.toISOString(),
      lastActivity: user.lastActivity.toISOString(),
    }));
  }

  /**
   * Get list of active (non-idle) user IDs for optimized broadcasting
   */
  getActiveUserIds(): string[] {
    return Array.from(this.state.users.values())
      .filter(user => !user.isIdle)
      .map(user => user.id);
  }

  getNodeLocks(): Record<string, string> {
    return Object.fromEntries(this.state.nodeLocks);
  }

  broadcastPresence(excludeUserId?: string): void {
    const payload: PresencePayload = {
      workflowId: this.state.workflowId,
      users: this.getUsers(),
      nodeLocks: this.getNodeLocks(),
    };

    if (excludeUserId) {
      this.io.to(this.roomName).except(`user:${excludeUserId}`).emit('presence', payload);
    } else {
      this.io.to(this.roomName).emit('presence', payload);
    }
  }

  // ============ Broadcasting ============

  broadcast(
    event: string,
    data: unknown,
    excludeUserId?: string
  ): void {
    if (excludeUserId) {
      // eslint-disable-next-line @typescript-eslint/no-explicit-any
      (this.io.to(this.roomName).except(`user:${excludeUserId}`) as any).emit(event, data);
    } else {
      // eslint-disable-next-line @typescript-eslint/no-explicit-any
      (this.io.to(this.roomName) as any).emit(event, data);
    }
  }

  // ============ Persistence ============

  private startSaveTimer(): void {
    this.saveTimer = setInterval(() => {
      this.flushPatches();
    }, this.saveInterval);
  }

  private async flushPatches(): Promise<void> {
    if (this.state.pendingPatches.length === 0) return;

    // During composer execution, discard echo patches.
    // The Python backend already wrote the correct state to DB;
    // these patches are just frontend echoes that would create duplicates.
    if (this.composerActive) {
      logger.debug({
        workflowId: this.state.workflowId,
        discardedCount: this.state.pendingPatches.length,
      }, 'Discarding echo patches during composer execution');
      this.state.pendingPatches = [];
      return;
    }

    const patchesToSave = [...this.state.pendingPatches];
    this.state.pendingPatches = [];

    try {
      // Combine all patches
      const allPatches = patchesToSave.flatMap((p) => p.patches);
      const lastUserId = patchesToSave[patchesToSave.length - 1].userId;
      const baseVersion = patchesToSave[0].version - 1;

      const result = await applyPatches(
        this.state.workflowId,
        lastUserId,
        allPatches as WorkflowOperation[],
        baseVersion
      );

      if (result.success) {
        this.state.lastSavedAt = new Date();

        // Notify clients
        this.io.to(this.roomName).emit('saved', {
          workflowId: this.state.workflowId,
          version: result.newVersion,
          savedAt: this.state.lastSavedAt.toISOString(),
          patchesCount: patchesToSave.length,
        });

        logger.info({
          workflowId: this.state.workflowId,
          version: result.newVersion,
          patchCount: patchesToSave.length,
        }, 'Patches saved to database');
      } else if (result.error === 'invalid_patch') {
        // Do NOT re-queue. A structurally invalid patch never becomes valid, so
        // retrying it means this room never saves anything again: every later
        // edit piles onto a queue whose first entry can only fail, users keep
        // seeing a correct-looking canvas, and all of it is lost on eviction.
        // Drop the batch instead, so the blast radius is these patches rather
        // than the rest of the session.
        logger.error({
          workflowId: this.state.workflowId,
          error: result.error,
          droppedPatchCount: patchesToSave.reduce((n, p) => n + p.patches.length, 0),
          droppedOperations: patchesToSave.flatMap((p) =>
            (p.patches as WorkflowOperation[]).map((operation) =>
              isIdAddressedOperation(operation)
                ? `${operation.op}:${'nodeId' in operation ? operation.nodeId : 'edge'}`
                : operation.path
            )
          ),
        }, 'Dropping unsaveable patch batch (invalid_patch) — room is now out of sync with the database and should be rejoined');
      } else {
        // Re-add patches to queue for retry
        this.state.pendingPatches = [...patchesToSave, ...this.state.pendingPatches];
        logger.error({
          workflowId: this.state.workflowId,
          error: result.error,
        }, 'Failed to save patches');
      }
    } catch (err) {
      // Re-add patches to queue for retry
      this.state.pendingPatches = [...patchesToSave, ...this.state.pendingPatches];
      logger.error({ err, workflowId: this.state.workflowId }, 'Error saving patches');
    }
  }

  async destroy(): Promise<void> {
    if (this.saveTimer) {
      clearInterval(this.saveTimer);
    }
    if (this.composerTimer) {
      clearTimeout(this.composerTimer);
      this.composerTimer = null;
    }
    this.composerActive = false;

    // Final flush
    await this.flushPatches();

    logger.info({ workflowId: this.state.workflowId }, 'Room destroyed');
  }
}
