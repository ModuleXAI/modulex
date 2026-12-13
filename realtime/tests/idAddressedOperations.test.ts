import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { WorkflowOperation } from '../src/services/workflowService.js';

const dbState = vi.hoisted(() => ({
  schema: {} as Record<string, unknown>,
  editVersion: 0,
  writtenSchema: null as Record<string, unknown> | null,
  historyOperations: [] as unknown[],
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
      dbState.historyOperations = JSON.parse(params![4] as string) as unknown[];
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

const { applyPatches } = await import('../src/services/workflowService.js');
const { handleBatch } = await import('../src/handlers/workflowEvents.js');
const { roomManager } = await import('../src/rooms/manager.js');

function node(id: string) {
  return {
    id,
    type: 'llm',
    name: id.toUpperCase(),
    description: '',
    enabled: true,
    x: 0,
    y: 0,
    config: {},
  };
}

function nestedSchema(nodes = [node('a'), node('b'), node('c')], edges: unknown[] = []) {
  const fields = Object.fromEntries(nodes.map(({ id, name }) => [
    id,
    { type: 'string', description: `Output from ${name}` },
  ]));
  return {
    workflow: {
      metadata: { name: 'Id operations', description: '', version: '1.0.0', tags: [] },
      config: {},
      state_schema: { fields },
      nodes,
      edges,
      entry_point: '__start__',
    },
  };
}

interface CapturedEvent {
  event: string;
  data: unknown;
}

function makeFakeIo(broadcasts: CapturedEvent[]) {
  const sink = { emit: (event: string, data: unknown) => broadcasts.push({ event, data }) };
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
      currentWorkflowId: 'wf-1',
      organizationId: 'org-1',
    },
    emit: (event: string, data: unknown) => emitted.push({ event, data }),
    // eslint-disable-next-line @typescript-eslint/no-explicit-any
  } as any;
  return { socket, emitted };
}

async function setupRoom(nodes = [node('a'), node('b'), node('c')], edges: unknown[] = []) {
  dbState.schema = structuredClone(nestedSchema(nodes, edges));
  dbState.editVersion = 0;
  dbState.writtenSchema = null;
  dbState.historyOperations = [];

  const broadcasts: CapturedEvent[] = [];
  roomManager.initialize(makeFakeIo(broadcasts));
  const room = await roomManager.getOrCreateRoom('wf-1', 'org-1');
  room.setFullSchema(structuredClone(nestedSchema(nodes, edges)) as never);
  return { room, broadcasts };
}

function writtenNodes(): Array<Record<string, unknown>> {
  return dbState.writtenSchema!.nodes as Array<Record<string, unknown>>;
}

beforeEach(() => {
  dbState.schema = nestedSchema();
  dbState.editVersion = 0;
  dbState.writtenSchema = null;
  dbState.historyOperations = [];
});

afterEach(async () => {
  await roomManager.removeRoom('wf-1');
  vi.clearAllMocks();
});

describe('applyPatches id-addressed translation under the row lock', () => {
  it('resolves each node id against the document produced by earlier operations', async () => {
    const result = await applyPatches('wf-1', 'user-1', [
      { op: 'remove_node', nodeId: 'a' },
      {
        op: 'update_node',
        nodeId: 'b',
        patch: { op: 'add', path: '/name', value: 'B2' },
      },
      {
        op: 'update_node',
        nodeId: 'c',
        patch: { op: 'add', path: '/name', value: 'C2' },
      },
    ] as never, 0);

    expect(result).toMatchObject({ success: true, newVersion: 1 });
    expect(writtenNodes().map(({ id, name }) => ({ id, name }))).toEqual([
      { id: 'b', name: 'B2' },
      { id: 'c', name: 'C2' },
    ]);
  });

  it('drops an operation for an unknown node id and applies the rest of the batch', async () => {
    const result = await applyPatches('wf-1', 'user-1', [
      {
        op: 'update_node',
        nodeId: 'ghost',
        patch: { op: 'add', path: '/name', value: 'Never written' },
      },
      {
        op: 'update_node',
        nodeId: 'b',
        patch: { op: 'add', path: '/description', value: 'Still applied' },
      },
    ] as never, 0);

    expect(result).toMatchObject({ success: true, newVersion: 1 });
    expect(writtenNodes().find(({ id }) => id === 'b')).toMatchObject({
      description: 'Still applied',
    });
    expect(writtenNodes().some(({ name }) => name === 'Never written')).toBe(false);
  });

  it.each([
    {
      name: 'delete then update',
      operations: [
        [{ op: 'remove_node', nodeId: 'a' }],
        [{
          op: 'update_node',
          nodeId: 'b',
          patch: { op: 'add', path: '/description', value: 'Edited by client 2' },
        }],
      ] as WorkflowOperation[][],
    },
    {
      name: 'update then delete',
      operations: [
        [{
          op: 'update_node',
          nodeId: 'b',
          patch: { op: 'add', path: '/description', value: 'Edited by client 2' },
        }],
        [{ op: 'remove_node', nodeId: 'a' }],
      ] as WorkflowOperation[][],
    },
  ])('converges when clients apply a delete and a different-node update: $name', async ({ operations }) => {
    const first = await applyPatches('wf-1', 'client-1', operations[0], 0);
    const second = await applyPatches('wf-1', 'client-2', operations[1], 1);

    expect(first).toMatchObject({ success: true, newVersion: 1 });
    expect(second).toMatchObject({ success: true, newVersion: 2 });
    expect(writtenNodes().map(({ id }) => id)).toEqual(['b', 'c']);
    expect(writtenNodes().find(({ id }) => id === 'b')).toMatchObject({
      description: 'Edited by client 2',
    });
  });
});

describe('handler batches use stable node identities', () => {
  it('deletes a node and updates later nodes without pre-delete indices', async () => {
    await setupRoom();
    const { socket, emitted } = makeFakeSocket();

    handleBatch(socket, {
      type: 'batch',
      version: 0,
      payload: {
        operations: [
          { type: 'node:delete', version: 0, payload: { nodeId: 'a' } },
          {
            type: 'node:update',
            version: 0,
            payload: { nodeId: 'b', updates: { name: 'B from batch' } },
          },
          {
            type: 'node:update',
            version: 0,
            payload: { nodeId: 'c', updates: { description: 'C from batch' } },
          },
        ],
      },
    });
    await roomManager.removeRoom('wf-1');

    expect(emitted.some(({ event }) => event === 'error')).toBe(false);
    expect(writtenNodes().map(({ id, name, description }) => ({ id, name, description })))
      .toEqual([
        { id: 'b', name: 'B from batch', description: '' },
        { id: 'c', name: 'C', description: 'C from batch' },
      ]);
  });

  it('clears every container member and incident edge in the deletion commit', async () => {
    const container = { ...node('loop-a'), type: 'loop' };
    const firstMember = { ...node('member-a'), parent_id: 'loop-a' };
    const secondMember = { ...node('member-b'), parent_id: 'loop-a' };
    const outside = { ...node('outside'), parent_id: null };
    await setupRoom(
      [container, firstMember, secondMember, outside],
      [
        { source: 'outside', target: 'loop-a' },
        { source: 'member-a', target: 'member-b' },
      ],
    );
    const { socket, emitted } = makeFakeSocket();

    handleBatch(socket, {
      type: 'batch',
      version: 0,
      payload: {
        operations: [
          { type: 'node:delete', version: 0, payload: { nodeId: 'loop-a' } },
        ],
      },
    });
    await roomManager.removeRoom('wf-1');

    expect(emitted.some(({ event }) => event === 'error')).toBe(false);
    expect(writtenNodes().map(({ id }) => id)).toEqual(['member-a', 'member-b', 'outside']);
    expect(writtenNodes().find(({ id }) => id === 'member-a')).toMatchObject({ parent_id: null });
    expect(writtenNodes().find(({ id }) => id === 'member-b')).toMatchObject({ parent_id: null });
    expect(dbState.writtenSchema!.edges).toEqual([
      { source: 'member-a', target: 'member-b' },
    ]);
    expect(dbState.historyOperations).toEqual(expect.arrayContaining([
      expect.objectContaining({ op: 'update_node', nodeId: 'member-a' }),
      expect.objectContaining({ op: 'update_node', nodeId: 'member-b' }),
      { op: 'remove_node_edges', nodeId: 'loop-a' },
      { op: 'remove_node', nodeId: 'loop-a' },
    ]));
  });
});
