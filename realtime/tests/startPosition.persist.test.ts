import { describe, it, expect, beforeEach, afterEach, vi } from 'vitest';

// ── Mocked DB boundary ──────────────────────────────────────────────────────
// Only the pg layer is faked. buildMovePatches, fast-json-patch (validate=true),
// and normalizeSchemaToFlat all run for real — that interaction is exactly what
// the §1 gate must exercise. A single mutable cell, shared between the hoisted
// vi.mock factory and the test body via vi.hoisted.
const dbState = vi.hoisted(() => ({
  schema: {} as Record<string, unknown>,
  editVersion: 0,
  lastWrittenSchema: null as Record<string, unknown> | null,
}));

vi.mock('../src/lib/database.js', () => {
  const run = (text: string, params?: unknown[]): { rows: unknown[] } => {
    if (text.includes('FOR UPDATE')) {
      // applyPatches: lock + read current schema
      return { rows: [{ workflow_schema: dbState.schema, edit_version: dbState.editVersion }] };
    }
    if (text.includes('UPDATE workflows')) {
      // params: [JSON.stringify(newSchema), newVersion, userId, workflowId]
      const written = JSON.parse(params![0] as string) as Record<string, unknown>;
      dbState.lastWrittenSchema = written;
      dbState.schema = written;
      dbState.editVersion = params![1] as number;
      return { rows: [] };
    }
    if (text.includes('workflow_edit_history')) {
      return { rows: [] };
    }
    if (text.includes('SELECT * FROM workflows')) {
      // getWorkflow (reload path)
      return {
        rows: [
          {
            id: 'wf-1',
            organization_id: 'org-1',
            creator_id: null,
            name: 'Test Workflow',
            description: null,
            version: '1.0.0',
            status: 'active',
            visibility: 'organization',
            workflow_schema: dbState.schema,
            input: {},
            config: {},
            edit_version: dbState.editVersion,
            last_edited_by: null,
            last_edited_at: null,
            live_deployment_id: null,
            created_at: new Date(),
            updated_at: new Date(),
          },
        ],
      };
    }
    if (text.includes('COALESCE(edit_version')) {
      // getWorkflowEditVersion (room creation)
      return { rows: [{ edit_version: dbState.editVersion }] };
    }
    return { rows: [] };
  };

  const client = {
    query: async (text: string, params?: unknown[]) => run(text, params),
    release: () => {},
  };

  return {
    db: {
      query: async (text: string, params?: unknown[]) => run(text, params).rows,
      transaction: async <T>(cb: (c: typeof client) => Promise<T>) => cb(client),
      getClient: async () => client,
      close: async () => {},
    },
  };
});

// Imports AFTER vi.mock (hoisted, so the mock is already installed).
const { handleNodeMove, handleNodesMove, handleBatch, handleWorkflowExternalSync } = await import('../src/handlers/workflowEvents.js');
const { roomManager } = await import('../src/rooms/manager.js');
const { getWorkflow } = await import('../src/services/workflowService.js');

// ── Test doubles for socket.io ──────────────────────────────────────────────
interface Captured {
  emitted: Array<{ event: string; payload: unknown }>;
  broadcasts: Array<{ event: string; data: any }>;
}

function makeFakeIo(captured: Captured) {
  const sink = {
    emit: (event: string, data: unknown) => {
      captured.broadcasts.push({ event, data });
    },
  };
  const room = {
    except: () => sink,
    emit: sink.emit,
  };
  return { to: () => room } as any;
}

function makeFakeSocket(captured: Captured) {
  return {
    data: {
      userId: 'user-1',
      userName: 'User One',
      currentWorkflowId: 'wf-1',
      organizationId: 'org-1',
    },
    emit: (event: string, payload: unknown) => {
      captured.emitted.push({ event, payload });
    },
  } as any;
}

// A nested { workflow: {...} } schema — the shape that triggers the §1 allowlist
// rebuild on write. nodes optionally seeded for the batch cases.
function nestedSchema(nodes: unknown[] = []) {
  return {
    workflow: {
      metadata: { name: 'Test Workflow', description: '', version: '1.0.0', tags: [] },
      config: {},
      state_schema: { fields: {} },
      nodes,
      edges: [],
      entry_point: '__start__',
    },
  };
}

function regularNode(id: string, x = 0, y = 0) {
  return { id, type: 'llm', name: id, description: '', enabled: true, x, y, config: {} };
}

// Flat (already-normalized) DB shape — what a row looks like after a prior write.
// This is the shape handleWorkflowExternalSync's Mode 2 reads (dbSchema.nodes,
// dbSchema.start_position, ... — no `workflow` wrapper).
function flatSchema(nodes: unknown[] = [], startPosition?: { x: number; y: number }) {
  const schema: Record<string, unknown> = {
    metadata: { name: 'Test Workflow', description: '', version: '1.0.0', tags: [] },
    config: {},
    state_schema: { fields: {} },
    nodes,
    edges: [],
    entry_point: '__start__',
  };
  if (startPosition) schema.start_position = startPosition;
  return schema;
}

async function setupRoom(nodes: unknown[] = []) {
  dbState.schema = nestedSchema(nodes);
  dbState.editVersion = 0;
  dbState.lastWrittenSchema = null;

  const captured: Captured = { emitted: [], broadcasts: [] };
  roomManager.initialize(makeFakeIo(captured));

  const room = await roomManager.getOrCreateRoom('wf-1', 'org-1');
  // Room's in-memory view mirrors the DB nested shape (so findNodeIndex works).
  room.setFullSchema(structuredClone(nestedSchema(nodes)) as never);

  return { captured, socket: makeFakeSocket(captured), room };
}

// Reload exactly as handleJoinWorkflow does: workflow = dbSchema.workflow || dbSchema.
async function reloadStartPosition() {
  const wf = await getWorkflow('wf-1');
  const dbSchema = wf!.workflowSchema as Record<string, any>;
  const workflow = (dbSchema.workflow || dbSchema) as Record<string, any>;
  return workflow;
}

afterEach(async () => {
  await roomManager.removeRoom('wf-1'); // clears save timer + final flush (no-op if already evicted)
  vi.clearAllMocks();
});

describe('START position persistence (Brief §5 release gate)', () => {
  it('🔴 GATE: __start__ node:move acks, broadcasts, and survives eviction → reload', async () => {
    const { captured, socket } = await setupRoom();

    handleNodeMove(socket, {
      type: 'node:move',
      version: 0,
      payload: { nodeId: '__start__', position: { x: 123, y: 456 } },
    });

    // ack, no error
    expect(captured.emitted.some((e) => e.event === 'ack')).toBe(true);
    expect(captured.emitted.some((e) => e.event === 'error')).toBe(false);

    // node:moved broadcast carries nodeId '__start__' (no FE remote change needed)
    const moved = captured.broadcasts.find((b) => b.event === 'node:moved');
    expect(moved).toBeDefined();
    expect(moved!.data.payload.nodeId).toBe('__start__');
    expect(moved!.data.payload.position).toEqual({ x: 123, y: 456 });

    // Force room eviction → final flush writes to (mocked) DB.
    await roomManager.removeRoom('wf-1');

    // The write itself carried start_position through normalizeSchemaToFlat.
    expect(dbState.lastWrittenSchema).not.toBeNull();
    expect(dbState.lastWrittenSchema!.start_position).toEqual({ x: 123, y: 456 });
    // And it persisted flat/top-level (no workflow wrapper, no ui nesting).
    expect('workflow' in dbState.lastWrittenSchema!).toBe(false);

    // Reload from DB → start_position is still there.
    const reloaded = await reloadStartPosition();
    expect(reloaded.start_position).toEqual({ x: 123, y: 456 });
  });

  it('batch nodes:move with __start__ + a regular node persists both to disjoint paths', async () => {
    const { captured, socket } = await setupRoom([regularNode('node-a', 0, 0)]);

    handleNodesMove(socket, {
      type: 'nodes:move',
      version: 0,
      payload: {
        moves: [
          { nodeId: '__start__', position: { x: 300, y: 400 } },
          { nodeId: 'node-a', position: { x: 50, y: 60 } },
        ],
      },
    });

    expect(captured.emitted.some((e) => e.event === 'ack')).toBe(true);
    expect(captured.broadcasts.some((b) => b.event === 'nodes:moved')).toBe(true);

    await roomManager.removeRoom('wf-1');

    // Disjoint paths both survive: start_position AND nodes[0].x/y.
    expect(dbState.lastWrittenSchema!.start_position).toEqual({ x: 300, y: 400 });
    const nodes = dbState.lastWrittenSchema!.nodes as Array<Record<string, unknown>>;
    expect(nodes[0]).toMatchObject({ id: 'node-a', x: 50, y: 60 });

    const reloaded = await reloadStartPosition();
    expect(reloaded.start_position).toEqual({ x: 300, y: 400 });
    expect((reloaded.nodes as Array<Record<string, unknown>>)[0]).toMatchObject({ x: 50, y: 60 });
  });

  it('operations-batch (batch event) routes __start__ + regular move through the same helper', async () => {
    const { captured, socket } = await setupRoom([regularNode('node-a', 0, 0)]);

    handleBatch(socket, {
      type: 'batch',
      version: 0,
      payload: {
        operations: [
          { type: 'node:move', version: 0, payload: { nodeId: '__start__', position: { x: 11, y: 22 } } },
          { type: 'nodes:move', version: 0, payload: { moves: [{ nodeId: 'node-a', position: { x: 5, y: 6 } }] } },
        ],
      },
    });

    expect(captured.emitted.some((e) => e.event === 'ack')).toBe(true);
    const moved = captured.broadcasts.find(
      (b) => b.event === 'node:moved' && b.data.payload.nodeId === '__start__',
    );
    expect(moved).toBeDefined();

    await roomManager.removeRoom('wf-1');

    expect(dbState.lastWrittenSchema!.start_position).toEqual({ x: 11, y: 22 });
    const nodes = dbState.lastWrittenSchema!.nodes as Array<Record<string, unknown>>;
    expect(nodes[0]).toMatchObject({ id: 'node-a', x: 5, y: 6 });
  });

  it('treats an unknown regular node id as an acknowledged no-op', async () => {
    const { captured, socket } = await setupRoom();

    handleNodeMove(socket, {
      type: 'node:move',
      version: 0,
      payload: { nodeId: 'does-not-exist', position: { x: 1, y: 2 } },
    });

    expect(captured.emitted.some((e) => e.event === 'error')).toBe(false);
    expect(captured.emitted.some((e) => e.event === 'ack')).toBe(true);
  });
});

describe('START position through external sync (composer path, Brief §4)', () => {
  it('Mode 2 (DB fetch): carries start_position from DB into the live room + broadcast', async () => {
    const { captured, room, socket } = await setupRoom();
    // Room currently has NO start_position; composer wrote one to the DB.
    dbState.schema = flatSchema([], { x: 777, y: 888 });
    dbState.editVersion = 5;

    await handleWorkflowExternalSync(socket, {
      type: 'workflow:external-sync',
      workflowId: 'wf-1',
      source: 'composer',
      editVersion: 5,
    });

    // In-memory room schema must now reflect the composer's start_position...
    expect(room.fullSchema?.workflow?.start_position).toEqual({ x: 777, y: 888 });
    // ...and it must be broadcast to peers (so the canvas updates without reload).
    const updated = captured.broadcasts.find((b) => b.event === 'workflow:external-updated');
    expect(updated).toBeDefined();
    expect(updated!.data.workflow.start_position).toEqual({ x: 777, y: 888 });
  });

  it('Mode 1 (direct data) without start_position preserves the room\'s current value', async () => {
    const { room, socket } = await setupRoom();
    // Simulate a user having dragged __start__ in the live room.
    room.setFullSchema({
      input: {},
      config: {},
      stream: {},
      workflow: { ...(flatSchema()), start_position: { x: 11, y: 22 } },
    } as never);

    await handleWorkflowExternalSync(socket, {
      type: 'workflow:external-sync',
      workflowId: 'wf-1',
      source: 'composer',
      editVersion: 6,
      workflow: {
        nodes: [],
        edges: [],
        metadata: { name: 'Test Workflow', description: '', version: '1.0.0', tags: [] },
        state_schema: { fields: {} },
        // no start_position in payload
      },
    });

    // The sync must NOT wipe the live drag position.
    expect(room.fullSchema?.workflow?.start_position).toEqual({ x: 11, y: 22 });
  });

  it('Mode 1 (direct data) with start_position lets the composer reposition __start__ live', async () => {
    const { room, socket } = await setupRoom();
    room.setFullSchema({
      input: {},
      config: {},
      stream: {},
      workflow: { ...(flatSchema()), start_position: { x: 11, y: 22 } },
    } as never);

    await handleWorkflowExternalSync(socket, {
      type: 'workflow:external-sync',
      workflowId: 'wf-1',
      source: 'composer',
      editVersion: 7,
      workflow: {
        nodes: [],
        edges: [],
        metadata: { name: 'Test Workflow', description: '', version: '1.0.0', tags: [] },
        state_schema: { fields: {} },
        start_position: { x: 99, y: 100 },
      },
    });

    expect(room.fullSchema?.workflow?.start_position).toEqual({ x: 99, y: 100 });
  });
});

describe('coordinate rounding contract (write rounds; broadcast relays original — Brief §2.2)', () => {
  // Characterization test pinning the intended behavior from the brief:
  //   - buildMovePatches rounds x/y on the WRITE side (integer storage).
  //   - the node:moved broadcast relays the ORIGINAL position ("exactly as
  //     today") for smooth live UX. The <1px divergence self-heals on reload.
  // If this contract is ever revisited with BE, update this test deliberately.
  it('persists rounded coords but broadcasts the original fractional position', async () => {
    const { captured, socket } = await setupRoom();

    handleNodeMove(socket, {
      type: 'node:move',
      version: 0,
      payload: { nodeId: '__start__', position: { x: 120.6, y: 239.4 } },
    });

    // Broadcast keeps the original (unrounded) position.
    const moved = captured.broadcasts.find((b) => b.event === 'node:moved');
    expect(moved!.data.payload.position).toEqual({ x: 120.6, y: 239.4 });

    await roomManager.removeRoom('wf-1');

    // Persistence stores the rounded integers.
    expect(dbState.lastWrittenSchema!.start_position).toEqual({ x: 121, y: 239 });
  });
});
