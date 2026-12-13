import { afterEach, describe, expect, it, vi } from 'vitest';
import type { Operation } from '../src/services/workflowService.js';

const dbState = vi.hoisted(() => ({
  schema: {} as Record<string, unknown>,
  editVersion: 0,
  writtenSchema: null as Record<string, unknown> | null,
  savedBatches: [] as Operation[][],
}));

vi.mock('../src/lib/database.js', () => {
  const run = (query: string, params?: unknown[]): { rows: unknown[] } => {
    if (query.includes('FOR UPDATE')) {
      return { rows: [{ workflow_schema: dbState.schema, edit_version: dbState.editVersion }] };
    }
    if (query.includes('UPDATE workflows')) {
      const schema = JSON.parse(params![0] as string) as Record<string, unknown>;
      dbState.schema = schema;
      dbState.writtenSchema = schema;
      dbState.editVersion = params![1] as number;
      return { rows: [] };
    }
    if (query.includes('workflow_edit_history')) {
      dbState.savedBatches.push(JSON.parse(params![4] as string) as Operation[]);
      return { rows: [] };
    }
    if (query.includes('COALESCE(edit_version')) {
      return { rows: [{ edit_version: dbState.editVersion }] };
    }
    return { rows: [] };
  };

  const client = {
    query: async (query: string, params?: unknown[]) => run(query, params),
    release: () => {},
  };

  return {
    db: {
      query: async (query: string, params?: unknown[]) => run(query, params).rows,
      transaction: async <T>(callback: (value: typeof client) => Promise<T>) => callback(client),
      getClient: async () => client,
      close: async () => {},
    },
  };
});

const { handleBatch, handleNodeAdd, handleNodeDelete, handleNodeMove, handleNodeUpdate } =
  await import('../src/handlers/workflowEvents.js');
const { roomManager } = await import('../src/rooms/manager.js');

interface CapturedEvent {
  event: string;
  data: unknown;
}

function makeFakeIo(broadcasts: CapturedEvent[]) {
  const sink = {
    emit: (event: string, data: unknown) => broadcasts.push({ event, data }),
  };
  const target = { except: () => sink, emit: sink.emit };
  // eslint-disable-next-line @typescript-eslint/no-explicit-any
  return { to: () => target } as any;
}

function makeFakeSocket(userId = 'user-1') {
  const emitted: CapturedEvent[] = [];
  const socket = {
    data: {
      userId,
      userName: userId,
      currentWorkflowId: 'wf-containers',
      organizationId: 'org-1',
    },
    emit: (event: string, data: unknown) => emitted.push({ event, data }),
    // eslint-disable-next-line @typescript-eslint/no-explicit-any
  } as any;
  return { socket, emitted };
}

function nestedSchema(nodes: unknown[] = [], edges: unknown[] = []) {
  const fields = Object.fromEntries(
    (nodes as Array<{ id: string }>).map((node) => [
      node.id,
      { type: 'string', description: `Output from ${node.id}` },
    ])
  );
  return {
    workflow: {
      metadata: { name: 'Containers', description: '', version: '1.0.0', tags: [] },
      config: {},
      state_schema: { fields },
      nodes,
      edges,
      entry_point: '__start__',
    },
  };
}

function loopNode(id: string) {
  return {
    id,
    type: 'loop',
    name: id,
    description: '',
    enabled: true,
    x: 400,
    y: 300,
    config: { loop_config: {} },
  };
}

function plainNode(id: string, parentId?: string) {
  return {
    id,
    type: 'llm',
    name: id,
    description: '',
    enabled: true,
    x: 10,
    y: 20,
    ...(parentId === undefined ? {} : { parent_id: parentId }),
    config: { llm_config: {} },
  };
}

function nodeById(id: string): Record<string, unknown> | undefined {
  return writtenNodes().find((node) => node.id === id);
}

async function setupRoom(nodes: unknown[] = [], edges: unknown[] = []) {
  dbState.schema = structuredClone(nestedSchema(nodes, edges));
  dbState.editVersion = 0;
  dbState.writtenSchema = null;
  dbState.savedBatches = [];

  const broadcasts: CapturedEvent[] = [];
  roomManager.initialize(makeFakeIo(broadcasts));
  const room = await roomManager.getOrCreateRoom('wf-containers', 'org-1');
  room.setFullSchema(structuredClone(nestedSchema(nodes, edges)) as never);
  return { room, broadcasts };
}

async function flushRoom(): Promise<void> {
  await roomManager.removeRoom('wf-containers');
}

function writtenNodes(): Array<Record<string, unknown>> {
  return dbState.writtenSchema!.nodes as Array<Record<string, unknown>>;
}

afterEach(async () => {
  await roomManager.removeRoom('wf-containers');
  vi.clearAllMocks();
});

describe('root-level container and render fields', () => {
  it('sets, changes, and clears parent_id at the node root', async () => {
    const { room } = await setupRoom([
      loopNode('loop-a'),
      loopNode('loop-b'),
      plainNode('member'),
    ]);
    const { socket, emitted } = makeFakeSocket();

    handleNodeUpdate(socket, {
      type: 'node:update',
      version: 0,
      payload: { nodeId: 'member', updates: { parent_id: 'loop-a' } },
    });
    expect(room.getNode('member')).toMatchObject({ parent_id: 'loop-a' });

    handleNodeUpdate(socket, {
      type: 'node:update',
      version: 1,
      payload: { nodeId: 'member', updates: { parent_id: 'loop-b' } },
    });
    expect(room.getNode('member')).toMatchObject({ parent_id: 'loop-b' });

    handleNodeUpdate(socket, {
      type: 'node:update',
      version: 2,
      payload: { nodeId: 'member', updates: { parent_id: null } },
    });
    expect(room.getNode('member')).toMatchObject({ parent_id: null });

    await flushRoom();

    expect(emitted.some(({ event }) => event === 'error')).toBe(false);
    expect(writtenNodes()[2]).toMatchObject({ parent_id: null });
    expect(writtenNodes()[2].config).not.toMatchObject({ parent_id: null });
    // The membership the document ENDED with, rather than the sequence of patches that produced
    // it: operations are addressed by node id now, so the patch shape is an implementation detail
    // of the persistence layer and asserting it pins the wrong thing.
    expect(writtenNodes().map((n) => n.parent_id ?? null)).toEqual([null, null, null]);
  });

  it('round-trips port_orientation and render_height at the node root', async () => {
    await setupRoom([plainNode('member')]);
    const { socket } = makeFakeSocket();

    handleNodeUpdate(socket, {
      type: 'node:update',
      version: 0,
      payload: {
        nodeId: 'member',
        updates: { port_orientation: 'vertical', render_height: 240 },
      },
    });
    await flushRoom();

    expect(writtenNodes()[0]).toMatchObject({
      port_orientation: 'vertical',
      render_height: 240,
    });
    expect(writtenNodes()[0].config).not.toMatchObject({
      port_orientation: 'vertical',
      render_height: 240,
    });
  });

  it('persists parent_id with converted coordinates atomically and never creates an edge', async () => {
    const edges = [{ source: 'member', target: 'peer' }];
    await setupRoom([loopNode('loop-a'), plainNode('member'), plainNode('peer')], edges);
    const { socket } = makeFakeSocket();

    handleNodeUpdate(socket, {
      type: 'node:update',
      version: 0,
      payload: {
        nodeId: 'member',
        updates: { parent_id: 'loop-a', x: 41, y: 59 },
      },
    });
    await flushRoom();

    // ONE batch is the load-bearing part: parent_id and the converted coordinates must land
    // together, or every other client sees the node jump.
    expect(dbState.savedBatches).toHaveLength(1);
    expect(writtenNodes()[1]).toMatchObject({ parent_id: 'loop-a', x: 41, y: 59 });
    expect(dbState.writtenSchema!.edges).toEqual(edges);
  });

  it('supports root membership fields through batched node:update operations', async () => {
    await setupRoom([loopNode('loop-a'), plainNode('member')]);
    const { socket } = makeFakeSocket();

    handleBatch(socket, {
      type: 'batch',
      version: 0,
      payload: {
        operations: [{
          type: 'node:update',
          version: 0,
          payload: {
            nodeId: 'member',
            updates: { parent_id: 'loop-a', port_orientation: 'horizontal', render_height: null },
          },
        }],
      },
    });
    await flushRoom();

    expect(writtenNodes()[1]).toMatchObject({
      parent_id: 'loop-a',
      port_orientation: 'horizontal',
      render_height: null,
    });
  });
});

describe('container deletion', () => {
  it('clears every loop member parent_id in the same commit before removing the container', async () => {
    await setupRoom([
      loopNode('loop-a'),
      plainNode('member-a', 'loop-a'),
      plainNode('member-b', 'loop-a'),
      plainNode('unrelated'),
    ]);
    const { socket } = makeFakeSocket();

    handleNodeDelete(socket, {
      type: 'node:delete',
      version: 0,
      payload: { nodeId: 'loop-a' },
    });
    await flushRoom();

    // ONE commit is the property worth pinning: members must never be observable as orphans
    // pointing at a node that is already gone.
    expect(dbState.savedBatches).toHaveLength(1);

    // What is deliberately NOT asserted any more: that the cleanup came before the removal in the
    // batch. Operations address nodes by id, so removing the container cannot shift anything out
    // from under them — that ordering constraint was a consequence of index addressing and went
    // away with it. Asserting it would pin the workaround instead of the behaviour.
    expect(nodeById('loop-a')).toBeUndefined();
    expect(nodeById('member-a')).toMatchObject({ parent_id: null });
    expect(nodeById('member-b')).toMatchObject({ parent_id: null });
    expect(nodeById('unrelated')!.parent_id).toBeUndefined();
    expect(dbState.writtenSchema!.edges).toEqual([]);
  });

  it('creates, patches, and deletes a loop container while un-parenting its member', async () => {
    vi.useFakeTimers();
    const { room } = await setupRoom([plainNode('member', 'loop-a')]);
    const { socket, emitted } = makeFakeSocket();
    const container = {
      id: 'loop-a',
      type: 'loop',
      name: 'Loop',
      description: '',
      enabled: true,
      x: 100,
      y: 200,
      config: {},
      loop_config: { loop_id: 'each', mode: 'for', iterations: 3 },
    };

    handleNodeAdd(socket, {
      type: 'node:add',
      version: 0,
      payload: { node: container },
    });
    await vi.advanceTimersByTimeAsync(2_000);
    expect(nodeById('loop-a')).toMatchObject({
      type: 'loop',
      config: { loop_config: { loop_id: 'each', mode: 'for', iterations: 3 } },
    });

    handleNodeUpdate(socket, {
      type: 'node:update',
      version: 1,
      payload: {
        nodeId: 'loop-a',
        updates: {
          loop_config: { loop_id: 'each', mode: 'for', iterations: 9 },
        },
      },
    });
    await vi.advanceTimersByTimeAsync(2_000);
    expect(room.getNode('loop-a')!.config).toEqual({
      loop_config: { loop_id: 'each', mode: 'for', iterations: 9 },
    });
    expect(nodeById('loop-a')!.config).toEqual({
      loop_config: { loop_id: 'each', mode: 'for', iterations: 9 },
    });

    handleNodeDelete(socket, {
      type: 'node:delete',
      version: 2,
      payload: { nodeId: 'loop-a' },
    });
    expect(room.getNode('loop-a')).toBeUndefined();
    await vi.advanceTimersByTimeAsync(2_000);

    expect(emitted.some(({ event }) => event === 'error')).toBe(false);
    expect(dbState.savedBatches).toHaveLength(3);
    // The un-parenting and the removal share the LAST batch, so no client can observe a member
    // still pointing at a container that is already gone.
    // Only the node-addressed ops: the batch also carries the state_schema field removal, which is
    // keyed by field name and never needed an index in the first place.
    expect(
      new Set(
        dbState.savedBatches[2]
          .map((op) => (op as { nodeId?: string }).nodeId)
          .filter(Boolean)
      )
    ).toEqual(new Set(['member', 'loop-a']));
    expect(writtenNodes()).toHaveLength(1);
    expect(nodeById('member')).toMatchObject({ parent_id: null });
  });

  it('un-parents container members through batch deletion too', async () => {
    await setupRoom([loopNode('loop-a'), plainNode('member', 'loop-a')]);
    const { socket } = makeFakeSocket();

    handleBatch(socket, {
      type: 'batch',
      version: 0,
      payload: {
        operations: [{
          type: 'node:delete',
          version: 0,
          payload: { nodeId: 'loop-a' },
        }],
      },
    });
    await flushRoom();

    expect(nodeById('member')).toMatchObject({ parent_id: null });
  });
});

describe('container collaboration and movement', () => {
  it('converges when one client parents a node while another edits a member', async () => {
    const edges = [{ source: 'member-a', target: 'member-b' }];
    const { broadcasts, room } = await setupRoom([
      loopNode('loop-a'),
      plainNode('member-a'),
      plainNode('member-b', 'loop-a'),
    ], edges);
    const clientA = makeFakeSocket('user-a');
    const clientB = makeFakeSocket('user-b');

    handleNodeUpdate(clientA.socket, {
      type: 'node:update',
      version: 0,
      payload: {
        nodeId: 'member-a',
        updates: { parent_id: 'loop-a', x: 30, y: 45 },
      },
    });
    handleNodeUpdate(clientB.socket, {
      type: 'node:update',
      version: 0,
      payload: {
        nodeId: 'member-b',
        updates: {
          name: 'Edited by client B',
          config: { llm_config: { model: 'gpt-collaboration' } },
        },
      },
    });

    expect(room.getNode('member-a')).toMatchObject({ parent_id: 'loop-a', x: 30, y: 45 });
    expect(room.getNode('member-b')).toMatchObject({
      name: 'Edited by client B',
      config: { llm_config: { model: 'gpt-collaboration' } },
    });
    await flushRoom();

    expect(clientA.emitted.some(({ event }) => event === 'error')).toBe(false);
    expect(clientB.emitted.some(({ event }) => event === 'error')).toBe(false);
    expect(nodeById('member-a')).toMatchObject({ parent_id: 'loop-a', x: 30, y: 45 });
    expect(nodeById('member-b')).toMatchObject({
      name: 'Edited by client B',
      config: { llm_config: { model: 'gpt-collaboration' } },
    });
    expect(
      broadcasts
        .filter(({ event }) => event === 'node:updated')
        .map(({ data }) => (data as { payload: { nodeId: string } }).payload.nodeId)
    ).toEqual(['member-a', 'member-b']);
    expect(dbState.savedBatches).toHaveLength(1);
    // Membership never derives a structural edge — the container-to-body and body-to-container
    // edges are the backend's to compute. Asserted on the written document rather than on the
    // patch shape, so it holds whatever the transport looks like.
    expect(dbState.writtenSchema!.edges).toEqual(edges);
  });

  it('moves only the container because member coordinates are already relative', async () => {
    await setupRoom([
      loopNode('loop-a'),
      plainNode('member-a', 'loop-a'),
      plainNode('member-b', 'loop-a'),
    ]);
    const { socket } = makeFakeSocket();

    handleNodeMove(socket, {
      type: 'node:move',
      version: 0,
      payload: { nodeId: 'loop-a', position: { x: 700, y: 500 } },
    });
    await flushRoom();

    // Only the container was written. Members are stored in ITS coordinate frame, so moving the
    // box must not touch them — a single batch that names one node is what proves that.
    expect(dbState.savedBatches).toHaveLength(1);
    expect(
      new Set(dbState.savedBatches[0].map((op) => (op as { nodeId?: string }).nodeId))
    ).toEqual(new Set(['loop-a']));
    expect(nodeById('loop-a')).toMatchObject({ x: 700, y: 500 });
    expect(nodeById('member-a')).toMatchObject({ parent_id: 'loop-a', x: 10, y: 20 });
    expect(nodeById('member-b')).toMatchObject({ parent_id: 'loop-a', x: 10, y: 20 });
  });
});
