/**
 * Routing patch paths across if_else / llm_router / loop / legacy conditional.
 *
 * ── How to add a test here ──────────────────────────────────────────────────
 * Every test in this file is a regression guard, so it must be verified by
 * MUTATION, not by passing: revert the fix it claims to guard and confirm the
 * test fails. A guard that passes both with and without the fix is decoration,
 * and it will not tell you anything the day someone reverts the fix for real.
 *
 * Two ways a test ends up as decoration, both of which happened on this change:
 *
 *   1. The FIXTURE already satisfies the fix. The first version of the
 *      optional-key tests used nodes that already had `default_target` and
 *      `body_end`, so `add` and `replace` behaved identically and the whole
 *      point went untested.
 *   2. The SCENARIO makes the mutation undetectable, whatever you assert. The
 *      first version of "leaves non-routing config keys alone" patched
 *      `llm_config` on an `llm` node — the key matched the node's own type, so
 *      the guard let it through with or without its routing-key scoping. No
 *      assertion could have caught that; the scenario had to change.
 *
 * (2) is the sharper one: topology/shape can make a mutation unobservable no
 * matter how the assertion is written. The backend hit the same thing on this
 * migration — a parallel fan-in test whose two legs were both fed from
 * `__start__`, so the merge saw complete state whether or not it had waited.
 *
 * A mutation audit of this file lives in
 * brief-from-modulex/2026-08-04-conditional-node-split-RESPONSE.md (§8).
 */
import { describe, it, expect, afterEach, vi } from 'vitest';
import {
  isIdAddressedOperation,
  type Operation,
  type WorkflowOperation,
} from '../src/services/workflowService.js';

// ── Mocked DB boundary ──────────────────────────────────────────────────────
// Same shape as tests/startPosition.persist.test.ts: only the pg layer is faked.
// fast-json-patch runs for real with validate=true, which is the whole point —
// a patch path that does not resolve against the stored row must fail here
// exactly as it would in production (Brief §6.2).
const dbState = vi.hoisted(() => ({
  schema: {} as Record<string, unknown>,
  editVersion: 0,
  lastWrittenSchema: null as Record<string, unknown> | null,
  // Patch batches that reached the DB successfully (from workflow_edit_history).
  savedBatches: [] as WorkflowOperation[][],
  updateCount: 0,
}));

vi.mock('../src/lib/database.js', () => {
  const run = (text: string, params?: unknown[]): { rows: unknown[] } => {
    if (text.includes('FOR UPDATE')) {
      return { rows: [{ workflow_schema: dbState.schema, edit_version: dbState.editVersion }] };
    }
    if (text.includes('UPDATE workflows')) {
      const written = JSON.parse(params![0] as string) as Record<string, unknown>;
      dbState.lastWrittenSchema = written;
      dbState.schema = written;
      dbState.editVersion = params![1] as number;
      dbState.updateCount += 1;
      return { rows: [] };
    }
    if (text.includes('workflow_edit_history')) {
      dbState.savedBatches.push(JSON.parse(params![4] as string) as WorkflowOperation[]);
      return { rows: [] };
    }
    if (text.includes('COALESCE(edit_version')) {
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

const { handleEdgeConnect, handleEdgeDisconnect, handleNodeDelete, handleNodeUpdate, handleBatch } =
  await import('../src/handlers/workflowEvents.js');
const { roomManager } = await import('../src/rooms/manager.js');

// ── Test doubles ────────────────────────────────────────────────────────────
interface Captured {
  emitted: Array<{ event: string; payload: unknown }>;
  broadcasts: Array<{ event: string; data: unknown }>;
}

function makeFakeIo(captured: Captured) {
  const sink = {
    emit: (event: string, data: unknown) => {
      captured.broadcasts.push({ event, data });
    },
  };
  const room = { except: () => sink, emit: sink.emit };
  // eslint-disable-next-line @typescript-eslint/no-explicit-any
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
    // eslint-disable-next-line @typescript-eslint/no-explicit-any
  } as any;
}

// ── Node fixtures: the exact before/after shapes from Brief §2 ──────────────

/** §2.1 "after" — the migrated expression node. */
function ifElseNode(id = 'route_1') {
  return {
    id,
    type: 'if_else',
    name: 'Route',
    description: '',
    enabled: true,
    x: 600,
    y: 200,
    config: {
      if_else_config: {
        expression_branches: [
          { id: 'branch_1', source: '{{classify}}', operator: 'contains', value: 'refund', target: 'refund_flow' },
          { id: 'branch_2', source: '{{classify}}', operator: 'contains', value: 'sales', target: '' },
        ],
        default_target: 'fallback',
        routes: { condition_1: 'refund_flow', condition_2: '', default: 'fallback' },
      },
    },
  };
}

/** §2.2 "after". Route keys are user-editable free text — `condition_3` is legal here. */
function llmRouterNode(id = 'triage') {
  return {
    id,
    type: 'llm_router',
    name: 'Triage',
    description: '',
    enabled: true,
    x: 400,
    y: 100,
    config: {
      llm_router_config: {
        llm: { integration_name: 'openai', provider_id: 'openai', model_id: 'gpt-5.2', temperature: 0.4 },
        routes: { sales: 'sales_flow', support: 'support_flow', condition_3: '' },
        prompt_template: 'Classify this request: {{input.message}}',
        default_target: 'fallback',
      },
    },
  };
}

/** §2.3 "after" — loop_config IS the LoopConfig, one level shallower. */
function loopNode(id = 'each_item') {
  return {
    id,
    type: 'loop',
    name: 'Each item',
    description: '',
    enabled: true,
    x: 200,
    y: 300,
    config: {
      loop_config: {
        loop_id: 'items',
        mode: 'foreach',
        collection: '{{fetch.items}}',
        parallel: false,
        max_iterations: 100,
        body_target: '',
        body_end: null,
        exit_target: 'summarize',
        accumulate: true,
        accumulate_from: null,
      },
    },
  };
}

/** §2.1 "before" — the deprecated combined type, expression variant. */
function legacyConditionalNode(id = 'route_1') {
  return {
    id,
    type: 'conditional',
    name: 'Route',
    description: '',
    enabled: true,
    x: 600,
    y: 200,
    config: {
      conditional_config: {
        condition_type: 'expression',
        expression_branches: [
          { id: 'branch_1', source: '{{classify}}', operator: 'contains', value: 'refund', target: 'refund_flow' },
          { id: 'branch_2', source: '{{classify}}', operator: 'contains', value: 'sales', target: '' },
        ],
        default_target: 'fallback',
        routes: { condition_1: 'refund_flow', condition_2: '', default: 'fallback' },
      },
    },
  };
}

/** §2.3 "before" — the deprecated combined type, loop variant (one level deeper). */
function legacyLoopNode(id = 'each_item') {
  return {
    id,
    type: 'conditional',
    name: 'Each item',
    description: '',
    enabled: true,
    x: 200,
    y: 300,
    config: {
      conditional_config: {
        condition_type: 'loop',
        loop_config: {
          loop_id: 'items',
          mode: 'foreach',
          collection: '{{fetch.items}}',
          parallel: false,
          max_iterations: 100,
          body_target: '',
          body_end: null,
          exit_target: 'summarize',
          accumulate: true,
          accumulate_from: null,
        },
      },
    },
  };
}

function plainNode(id: string) {
  return { id, type: 'llm', name: id, description: '', enabled: true, x: 0, y: 0, config: {} };
}

function nestedSchema(nodes: unknown[] = [], edges: unknown[] = []) {
  const fields: Record<string, unknown> = {};
  for (const node of nodes as Array<{ id: string }>) {
    fields[node.id] = { type: 'string', description: `Output from ${node.id}` };
  }
  return {
    workflow: {
      metadata: { name: 'Test Workflow', description: '', version: '1.0.0', tags: [] },
      config: {},
      state_schema: { fields },
      nodes,
      edges,
      entry_point: '__start__',
    },
  };
}

async function setupRoom(nodes: unknown[] = [], edges: unknown[] = []) {
  dbState.schema = structuredClone(nestedSchema(nodes, edges));
  dbState.editVersion = 0;
  dbState.lastWrittenSchema = null;
  dbState.savedBatches = [];
  dbState.updateCount = 0;

  const captured: Captured = { emitted: [], broadcasts: [] };
  roomManager.initialize(makeFakeIo(captured));

  const room = await roomManager.getOrCreateRoom('wf-1', 'org-1');
  room.setFullSchema(structuredClone(nestedSchema(nodes, edges)) as never);

  return { captured, socket: makeFakeSocket(captured), room };
}

/**
 * Evict the room (final flush) and return every patch that reached the DB.
 * A batch that fast-json-patch rejected never appears here.
 */
async function flushAndCollect(): Promise<WorkflowOperation[]> {
  await roomManager.removeRoom('wf-1');
  return dbState.savedBatches.flat();
}

function paths(patches: WorkflowOperation[]): string[] {
  return patches.map((operation) => {
    if (!isIdAddressedOperation(operation)) return operation.path;
    if (operation.op === 'update_node') {
      return `node:${operation.nodeId}${operation.patch.path}`;
    }
    if (operation.op === 'add_node' || operation.op === 'remove_node') {
      return `node:${operation.nodeId}`;
    }
    return operation.op;
  });
}

function findNodePatch(
  patches: WorkflowOperation[],
  nodeId: string,
  path: string
): Operation | undefined {
  const operation = patches.find((candidate) =>
    isIdAddressedOperation(candidate) &&
    candidate.op === 'update_node' &&
    candidate.nodeId === nodeId &&
    candidate.patch.path === path
  );
  return operation && isIdAddressedOperation(operation) && operation.op === 'update_node'
    ? operation.patch
    : undefined;
}

/** The node as it actually landed in the database. */
function writtenNode(index: number): Record<string, unknown> {
  const nodes = dbState.lastWrittenSchema!.nodes as Array<Record<string, unknown>>;
  return nodes[index];
}

afterEach(async () => {
  await roomManager.removeRoom('wf-1');
  vi.useRealTimers();
  vi.clearAllMocks();
});

// ════════════════════════════════════════════════════════════════════════════
// §3.7 — the four types produce the right paths
// ════════════════════════════════════════════════════════════════════════════

describe('if_else patch paths (Brief §2.1, §4)', () => {
  it('edge:connect on condition_2 writes expression_branches[1].target and the routes mirror', async () => {
    const { socket, captured } = await setupRoom([ifElseNode(), plainNode('sales_flow')]);

    handleEdgeConnect(socket, {
      type: 'edge:connect',
      version: 0,
      payload: { source: 'route_1', target: 'sales_flow', sourceHandle: 'condition_2' },
    });

    expect(captured.emitted.some((e) => e.event === 'error')).toBe(false);
    const saved = await flushAndCollect();

    // 1-indexed handle -> 0-indexed array.
    expect(findNodePatch(saved, 'route_1', '/config/if_else_config/expression_branches/1/target'))
      .toMatchObject({ op: 'add', value: 'sales_flow' });
    expect(findNodePatch(saved, 'route_1', '/config/if_else_config/routes/condition_2'))
      .toMatchObject({ op: 'add', value: 'sales_flow' });

    expect(paths(saved).some((p) => p.includes('conditional_config'))).toBe(false);

    // And it actually landed in the row (i.e. fast-json-patch resolved the path).
    const cfg = (writtenNode(0).config as Record<string, any>).if_else_config;
    expect(cfg.expression_branches[1].target).toBe('sales_flow');
    expect(cfg.routes.condition_2).toBe('sales_flow');
  });

  it('edge:connect on default writes if_else_config.default_target', async () => {
    const { socket } = await setupRoom([ifElseNode(), plainNode('fallback_2')]);

    handleEdgeConnect(socket, {
      type: 'edge:connect',
      version: 0,
      payload: { source: 'route_1', target: 'fallback_2', sourceHandle: 'default' },
    });

    const saved = await flushAndCollect();
    expect(findNodePatch(saved, 'route_1', '/config/if_else_config/default_target'))
      .toMatchObject({ op: 'add', value: 'fallback_2' });
  });

  it('edge:disconnect clears the branch target to "" and default_target to null', async () => {
    const edges = [
      { source: 'route_1', target: 'refund_flow', sourceHandle: 'condition_1' },
      { source: 'route_1', target: 'fallback', sourceHandle: 'default' },
    ];
    const { socket } = await setupRoom(
      [ifElseNode(), plainNode('refund_flow'), plainNode('fallback')],
      edges,
    );

    handleEdgeDisconnect(socket, {
      type: 'edge:disconnect',
      version: 0,
      payload: { source: 'route_1', target: 'refund_flow', sourceHandle: 'condition_1' },
    });
    handleEdgeDisconnect(socket, {
      type: 'edge:disconnect',
      version: 1,
      payload: { source: 'route_1', target: 'fallback', sourceHandle: 'default' },
    });

    const saved = await flushAndCollect();
    expect(findNodePatch(saved, 'route_1', '/config/if_else_config/expression_branches/0/target'))
      .toMatchObject({ op: 'add', value: '' });
    expect(findNodePatch(saved, 'route_1', '/config/if_else_config/routes/condition_1'))
      .toMatchObject({ op: 'add', value: '' });
    // default_target clears to null, not '' — it is Optional[str] server-side.
    expect(findNodePatch(saved, 'route_1', '/config/if_else_config/default_target'))
      .toMatchObject({ op: 'add', value: null });
  });
});

describe('llm_router patch paths (Brief §4 — the handle IS the route key)', () => {
  it('writes routes[<handle>] and never parses a condition_-prefixed route key as a branch', async () => {
    const { socket } = await setupRoom([llmRouterNode(), plainNode('sales_flow')]);

    // A user is free to name a route "condition_3". It must land in routes, NOT
    // in a non-existent expression_branches[2].
    handleEdgeConnect(socket, {
      type: 'edge:connect',
      version: 0,
      payload: { source: 'triage', target: 'sales_flow', sourceHandle: 'condition_3' },
    });

    const saved = await flushAndCollect();
    expect(findNodePatch(saved, 'triage', '/config/llm_router_config/routes/condition_3'))
      .toMatchObject({ op: 'add', value: 'sales_flow' });
    expect(paths(saved).some((p) => p.includes('expression_branches'))).toBe(false);
    expect(paths(saved).some((p) => p.includes('conditional_config'))).toBe(false);

    const cfg = (writtenNode(0).config as Record<string, any>).llm_router_config;
    expect(cfg.routes.condition_3).toBe('sales_flow');
    expect(cfg.expression_branches).toBeUndefined();
  });

  it('node delete clears the llm_router route that pointed at it', async () => {
    // Routing node FIRST so its index is not shifted by the removal (see the
    // characterization test at the bottom of this file).
    const { socket } = await setupRoom([llmRouterNode(), plainNode('sales_flow')]);

    handleNodeDelete(socket, {
      type: 'node:delete',
      version: 0,
      payload: { nodeId: 'sales_flow' },
    });

    const saved = await flushAndCollect();
    expect(findNodePatch(saved, 'triage', '/config/llm_router_config/routes/sales'))
      .toMatchObject({ op: 'add', value: '' });

    const cfg = (writtenNode(0).config as Record<string, any>).llm_router_config;
    expect(cfg.routes.sales).toBe('');
    expect(cfg.routes.support).toBe('support_flow');
  });
});

describe('loop patch paths (Brief §2.3 — one segment shallower)', () => {
  it('edge:connect on loop-body writes config/loop_config/body_target with NO conditional_config segment', async () => {
    const { socket } = await setupRoom([loopNode(), plainNode('process')]);

    handleEdgeConnect(socket, {
      type: 'edge:connect',
      version: 0,
      payload: { source: 'each_item', target: 'process', sourceHandle: 'loop-body' },
    });

    const saved = await flushAndCollect();
    expect(findNodePatch(saved, 'each_item', '/config/loop_config/body_target'))
      .toMatchObject({ op: 'add', value: 'process' });
    expect(paths(saved).some((p) => p.includes('conditional_config'))).toBe(false);

    const cfg = (writtenNode(0).config as Record<string, any>).loop_config;
    expect(cfg.body_target).toBe('process');
    // Depth check: loop_config is the LoopConfig itself, not a wrapper.
    expect(cfg.loop_config).toBeUndefined();
    expect(cfg.loop_id).toBe('items');
  });

  it('loop-cycle is a real targetHandle mapping to body_end (DoD: was silently null)', async () => {
    const { socket } = await setupRoom([loopNode(), plainNode('score')]);

    handleEdgeConnect(socket, {
      type: 'edge:connect',
      version: 0,
      payload: { source: 'score', target: 'each_item', targetHandle: 'loop-cycle' },
    });

    const saved = await flushAndCollect();
    expect(findNodePatch(saved, 'each_item', '/config/loop_config/body_end'))
      .toMatchObject({ op: 'add', value: 'score' });
    expect((writtenNode(0).config as Record<string, any>).loop_config.body_end).toBe('score');
  });

  it('disconnecting the cycle clears body_end to null (not "")', async () => {
    const edges = [{ source: 'score', target: 'each_item', targetHandle: 'loop-cycle' }];
    const node = loopNode();
    node.config.loop_config.body_end = 'score' as never;
    const { socket } = await setupRoom([node, plainNode('score')], edges);

    handleEdgeDisconnect(socket, {
      type: 'edge:disconnect',
      version: 0,
      payload: { source: 'score', target: 'each_item', targetHandle: 'loop-cycle' },
    });

    const saved = await flushAndCollect();
    expect(findNodePatch(saved, 'each_item', '/config/loop_config/body_end'))
      .toMatchObject({ op: 'add', value: null });
    expect((writtenNode(0).config as Record<string, any>).loop_config.body_end).toBeNull();
  });

  it('node delete clears body_target/body_end/exit_target at the shallow path', async () => {
    const node = loopNode();
    node.config.loop_config.body_target = 'process' as never;
    node.config.loop_config.body_end = 'process' as never;
    node.config.loop_config.exit_target = 'process' as never;

    const { socket } = await setupRoom([node, plainNode('process')]);

    handleNodeDelete(socket, { type: 'node:delete', version: 0, payload: { nodeId: 'process' } });

    const saved = await flushAndCollect();
    expect(findNodePatch(saved, 'each_item', '/config/loop_config/body_target'))
      .toMatchObject({ op: 'add', value: '' });
    expect(findNodePatch(saved, 'each_item', '/config/loop_config/body_end'))
      .toMatchObject({ op: 'add', value: null });
    expect(findNodePatch(saved, 'each_item', '/config/loop_config/exit_target'))
      .toMatchObject({ op: 'add', value: '' });
    expect(paths(saved).some((p) => p.includes('conditional_config'))).toBe(false);
  });

  it('a loop node is NOT a branch routing node — an unknown handle writes nothing', async () => {
    const { room } = await setupRoom([loopNode()]);
    expect(room.isLoopNode('each_item')).toBe(true);
    expect(room.isBranchRoutingNode('each_item')).toBe(false);
    expect(room.routingConfigKey('each_item')).toBe('loop_config');
    expect(room.loopConfigPath('each_item')).toBe('loop_config');
    expect(room.getLoopConfig('each_item')).toMatchObject({ loop_id: 'items' });
  });
});

// ════════════════════════════════════════════════════════════════════════════
// The legacy type must keep producing byte-identical paths
// ════════════════════════════════════════════════════════════════════════════

describe('legacy conditional still produces the pre-split paths', () => {
  it('expression variant: routes + expression_branches under conditional_config', async () => {
    const { socket } = await setupRoom([legacyConditionalNode(), plainNode('sales_flow')]);

    handleEdgeConnect(socket, {
      type: 'edge:connect',
      version: 0,
      payload: { source: 'route_1', target: 'sales_flow', sourceHandle: 'condition_2' },
    });

    const saved = await flushAndCollect();
    expect(findNodePatch(saved, 'route_1', '/config/conditional_config/routes/condition_2'))
      .toMatchObject({ op: 'add', value: 'sales_flow' });
    expect(findNodePatch(saved, 'route_1', '/config/conditional_config/expression_branches/1/target'))
      .toMatchObject({ op: 'add', value: 'sales_flow' });
    // No new-type key leaked in.
    expect(paths(saved).some((p) => p.includes('if_else_config'))).toBe(false);
  });

  it('loop variant: the deep conditional_config/loop_config path', async () => {
    const { socket, room } = await setupRoom([legacyLoopNode(), plainNode('process')]);

    expect(room.isLoopNode('each_item')).toBe(true);
    expect(room.isBranchRoutingNode('each_item')).toBe(false);
    expect(room.loopConfigPath('each_item')).toBe('conditional_config/loop_config');

    handleEdgeConnect(socket, {
      type: 'edge:connect',
      version: 0,
      payload: { source: 'each_item', target: 'process', sourceHandle: 'loop-body' },
    });

    const saved = await flushAndCollect();
    expect(findNodePatch(saved, 'each_item', '/config/conditional_config/loop_config/body_target'))
      .toMatchObject({ op: 'add', value: 'process' });
  });

  it('node delete clears legacy routes AND (newly) expression_branches + default_target', async () => {
    const node = legacyConditionalNode();
    node.config.conditional_config.expression_branches[1].target = 'fallback' as never;
    node.config.conditional_config.routes.condition_2 = 'fallback' as never;

    const { socket } = await setupRoom([node, plainNode('fallback')]);

    handleNodeDelete(socket, { type: 'node:delete', version: 0, payload: { nodeId: 'fallback' } });

    const saved = await flushAndCollect();
    // Pre-split behaviour, unchanged:
    expect(findNodePatch(saved, 'route_1', '/config/conditional_config/routes/condition_2'))
      .toMatchObject({ op: 'add', value: '' });
    expect(findNodePatch(saved, 'route_1', '/config/conditional_config/routes/default'))
      .toMatchObject({ op: 'add', value: '' });
    // §3.3 additions — these references used to survive the delete:
    expect(findNodePatch(saved, 'route_1', '/config/conditional_config/expression_branches/1/target'))
      .toMatchObject({ op: 'add', value: '' });
    expect(findNodePatch(saved, 'route_1', '/config/conditional_config/default_target'))
      .toMatchObject({ op: 'add', value: null });

    const cfg = (writtenNode(0).config as Record<string, any>).conditional_config;
    expect(cfg.expression_branches[1].target).toBe('');
    expect(cfg.default_target).toBeNull();
  });

  it('if_else node delete clears expression_branches[i].target and default_target', async () => {
    const node = ifElseNode();
    node.config.if_else_config.expression_branches[1].target = 'fallback' as never;

    const { socket } = await setupRoom([node, plainNode('fallback')]);

    handleNodeDelete(socket, { type: 'node:delete', version: 0, payload: { nodeId: 'fallback' } });

    const saved = await flushAndCollect();
    expect(findNodePatch(saved, 'route_1', '/config/if_else_config/expression_branches/1/target'))
      .toMatchObject({ op: 'add', value: '' });
    expect(findNodePatch(saved, 'route_1', '/config/if_else_config/default_target'))
      .toMatchObject({ op: 'add', value: null });
    expect(findNodePatch(saved, 'route_1', '/config/if_else_config/routes/default'))
      .toMatchObject({ op: 'add', value: '' });
  });
});

describe('batch operations take the same routing path builder', () => {
  it('edge:connect inside a batch uses the per-type config key', async () => {
    const { socket } = await setupRoom([loopNode(), ifElseNode('route_1'), plainNode('process')]);

    handleBatch(socket, {
      type: 'batch',
      version: 0,
      payload: {
        operations: [
          {
            type: 'edge:connect',
            version: 0,
            payload: { source: 'each_item', target: 'process', sourceHandle: 'loop-body' },
          },
          {
            type: 'edge:connect',
            version: 0,
            payload: { source: 'route_1', target: 'process', sourceHandle: 'condition_1' },
          },
        ],
      },
    });

    const saved = await flushAndCollect();
    expect(paths(saved)).toContain('node:each_item/config/loop_config/body_target');
    expect(paths(saved)).toContain('node:route_1/config/if_else_config/expression_branches/0/target');
    expect(paths(saved).some((p) => p.includes('conditional_config'))).toBe(false);
  });
});

// ════════════════════════════════════════════════════════════════════════════
// BE reply Q2 — setting an optional key for the FIRST time must not reject the
// batch. These are the regressions that fail if any of these ops goes back to
// `replace`; the fixtures above all happen to have the keys already present.
// ════════════════════════════════════════════════════════════════════════════

describe('optional keys absent from stored JSON (BE reply Q2)', () => {
  it('wiring `default` on an if_else with no default_target key persists', async () => {
    const node = ifElseNode();
    // A half-configured node exactly as the builder produces it: branches added,
    // nothing wired yet, so neither key exists in the row.
    delete (node.config.if_else_config as Record<string, unknown>).default_target;
    delete (node.config.if_else_config.routes as Record<string, unknown>).default;

    const { socket, captured } = await setupRoom([node, plainNode('fallback')]);

    handleEdgeConnect(socket, {
      type: 'edge:connect',
      version: 0,
      payload: { source: 'route_1', target: 'fallback', sourceHandle: 'default' },
    });

    expect(captured.emitted.some((e) => e.event === 'error')).toBe(false);
    await flushAndCollect();

    // With `replace` this whole batch — the edge included — would have been rejected.
    expect(dbState.updateCount).toBe(1);
    const cfg = (writtenNode(0).config as Record<string, any>).if_else_config;
    expect(cfg.default_target).toBe('fallback');
    expect(cfg.routes.default).toBe('fallback');
    expect((dbState.lastWrittenSchema!.edges as unknown[]).length).toBe(1);
  });

  it('wiring a brand-new llm_router route key persists', async () => {
    const node = llmRouterNode();
    delete (node.config.llm_router_config.routes as Record<string, unknown>).condition_3;

    const { socket } = await setupRoom([node, plainNode('sales_flow')]);

    handleEdgeConnect(socket, {
      type: 'edge:connect',
      version: 0,
      payload: { source: 'triage', target: 'sales_flow', sourceHandle: 'brand new route' },
    });

    await flushAndCollect();
    expect(dbState.updateCount).toBe(1);
    expect((writtenNode(0).config as Record<string, any>).llm_router_config.routes['brand new route'])
      .toBe('sales_flow');
  });

  it('wiring loop-cycle on a loop_config with no body_end key persists', async () => {
    const node = loopNode();
    // body_end is Optional[str] = None server-side, so it is often simply absent.
    delete (node.config.loop_config as Record<string, unknown>).body_end;

    const { socket } = await setupRoom([node, plainNode('score')]);

    handleEdgeConnect(socket, {
      type: 'edge:connect',
      version: 0,
      payload: { source: 'score', target: 'each_item', targetHandle: 'loop-cycle' },
    });

    await flushAndCollect();
    expect(dbState.updateCount).toBe(1);
    expect((writtenNode(0).config as Record<string, any>).loop_config.body_end).toBe('score');
  });

  it('node delete clears a loop exit_target that is absent from the row', async () => {
    const node = loopNode();
    node.config.loop_config.body_target = 'process' as never;
    // exit_target has a server-side default, so stored JSON frequently omits it —
    // but the room's copy still carries a value pointing at the deleted node.
    const { socket, room } = await setupRoom([node, plainNode('process')]);
    const roomLoop = room.getLoopConfig('each_item')!;
    roomLoop.exit_target = 'process';
    delete ((dbState.schema as any).workflow.nodes[0].config.loop_config).exit_target;

    handleNodeDelete(socket, { type: 'node:delete', version: 0, payload: { nodeId: 'process' } });

    await flushAndCollect();
    expect(dbState.updateCount).toBe(1);
    const cfg = (writtenNode(0).config as Record<string, any>).loop_config;
    expect(cfg.body_target).toBe('');
    expect(cfg.exit_target).toBe('');
    // The node removal itself survived, which is the point.
    expect((dbState.lastWrittenSchema!.nodes as unknown[]).length).toBe(1);
  });

  it('renaming a node that has no state_schema field persists (parent, not key, is missing)', async () => {
    // `add` cannot rescue this one — the missing part is fields/<id>, so the
    // patch has to be skipped instead. Reproduces a rename of a node whose
    // state field an external sync never created.
    const { socket, room, captured } = await setupRoom([plainNode('orphan')]);
    delete (room.workflow!.state_schema.fields as Record<string, unknown>).orphan;
    delete ((dbState.schema as any).workflow.state_schema.fields).orphan;

    handleNodeUpdate(socket, {
      type: 'node:update',
      version: 0,
      payload: { nodeId: 'orphan', updates: { name: 'Renamed' } },
    });

    expect(captured.emitted.some((e) => e.event === 'error')).toBe(false);
    const saved = await flushAndCollect();

    expect(paths(saved).some((p) => p.includes('state_schema/fields/orphan'))).toBe(false);
    expect(dbState.updateCount).toBe(1);
    expect(writtenNode(0).name).toBe('Renamed');
  });

  it('updating a stored node that lacks name/description/enabled persists', async () => {
    // The backend's NodeDefinition has name/description as Optional[str] = None,
    // enabled with a default, and does not declare `config` at all — so a node
    // written by an import, a template or an API client can legitimately arrive
    // without them, even though every current writer emits all six keys.
    const node = plainNode('sparse') as Record<string, unknown>;
    delete node.name;
    delete node.description;
    delete node.enabled;
    delete node.config;

    const { socket, captured } = await setupRoom([node]);

    handleNodeUpdate(socket, {
      type: 'node:update',
      version: 0,
      payload: {
        nodeId: 'sparse',
        updates: { name: 'Now Named', description: 'now described', enabled: false },
      },
    });

    expect(captured.emitted.some((e) => e.event === 'error')).toBe(false);
    await flushAndCollect();

    // With `replace` the first patch alone would have rejected the batch.
    expect(dbState.updateCount).toBe(1);
    expect(writtenNode(0)).toMatchObject({
      id: 'sparse',
      name: 'Now Named',
      description: 'now described',
      enabled: false,
    });
  });

  it('x/y keep `replace` — they are genuinely required, so it stays an invariant check', async () => {
    const { socket } = await setupRoom([plainNode('node_a')]);

    handleNodeUpdate(socket, {
      type: 'node:update',
      version: 0,
      payload: { nodeId: 'node_a', updates: { name: 'Renamed' } },
    });

    const saved = await flushAndCollect();
    // Nothing in this file should have turned the relative move patches into `add`:
    // `add` on /x is still an object member, but x/y are required
    // backend fields, so `replace` correctly fails loudly if one is missing.
    const { buildMovePatches } = await import('../src/handlers/movePatches.js');
    const movePatches = buildMovePatches('node_a', { x: 1, y: 2 });
    expect(movePatches.every((operation) =>
      isIdAddressedOperation(operation) &&
      operation.op === 'update_node' &&
      operation.patch.op === 'replace'
    )).toBe(true);
    expect(saved.length).toBeGreaterThan(0);
  });

  it('still writes the state_schema description when the field DOES exist', async () => {
    const { socket } = await setupRoom([plainNode('node_a')]);

    handleNodeUpdate(socket, {
      type: 'node:update',
      version: 0,
      payload: { nodeId: 'node_a', updates: { name: 'Renamed' } },
    });

    await flushAndCollect();
    const fields = (dbState.lastWrittenSchema!.state_schema as Record<string, any>).fields;
    expect(fields.node_a.description).toBe('Output from Renamed');
  });
});

// ════════════════════════════════════════════════════════════════════════════
// §6.2 — the save-queue poisoning defences
// ════════════════════════════════════════════════════════════════════════════

describe('§6.2 defence 1 — a stale conditional_config patch is dropped, not grafted', () => {
  it('drops the mismatched patch, keeps the co-batched edit, and still saves', async () => {
    const { room } = await setupRoom([ifElseNode(), plainNode('refund_flow')]);

    // Exactly what an old frontend tab (or an old WS instance mid rolling
    // deploy) emits against a node the migration has already rewritten.
    const result = room.applyWorkflowPatches('user-1', [
      {
        op: 'add',
        path: '/workflow/nodes/0/config/conditional_config/routes/condition_1',
        value: 'refund_flow',
      },
      // An unrelated edit batched alongside it must survive.
      { op: 'replace', path: '/workflow/nodes/0/name', value: 'Renamed' },
    ]);

    expect(result.success).toBe(true);

    // In memory: no conditional_config was grafted onto the if_else node.
    const node = room.getNode('route_1')!;
    expect((node.config as Record<string, unknown>).conditional_config).toBeUndefined();
    expect(node.name).toBe('Renamed');

    const saved = await flushAndCollect();

    // The bad patch never reached the DB...
    expect(paths(saved).some((p) => p.includes('conditional_config'))).toBe(false);
    // ...and the batch was NOT rejected — the co-batched edit persisted.
    expect(dbState.updateCount).toBe(1);
    expect(writtenNode(0).name).toBe('Renamed');
    expect((writtenNode(0).config as Record<string, unknown>).conditional_config).toBeUndefined();
  });

  it('does not interfere with a legitimate legacy conditional_config patch', async () => {
    const { room } = await setupRoom([legacyConditionalNode()]);

    room.applyWorkflowPatches('user-1', [
      {
        op: 'add',
        path: '/workflow/nodes/0/config/conditional_config/routes/condition_1',
        value: 'refund_flow',
      },
    ]);

    const saved = await flushAndCollect();
    expect(paths(saved)).toContain('/workflow/nodes/0/config/conditional_config/routes/condition_1');
  });

  it('leaves non-routing config keys alone even when they do NOT match the node type', async () => {
    // The scenario has to MISMATCH for this to test anything. An `llm` node
    // patched at `llm_config` matches its own config key, so the guard passes it
    // whether or not the routing-key scoping exists — that version of this test
    // was decoration, undetectable by any assertion.
    //
    // An `agent` node carrying an `llm_config` alongside its `agent_config` is
    // the real case: the backend's NodeDefinition declares every `*_config`
    // field as Optional on every node, and only enforces one-per-type for
    // ROUTING types, so this shape validates server-side. Dropping a patch to it
    // would be a genuine regression — the guard must stay out of config shapes
    // it has not verified.
    const agentNode = {
      ...plainNode('agent_1'),
      type: 'agent',
      config: { agent_config: { instructions: 'hi' }, llm_config: { model: 'a' } },
    };
    const { room } = await setupRoom([agentNode]);

    room.applyWorkflowPatches('user-1', [
      { op: 'replace', path: '/workflow/nodes/0/config/llm_config/model', value: 'b' },
    ]);

    const saved = await flushAndCollect();
    expect(paths(saved)).toContain('/workflow/nodes/0/config/llm_config/model');
    expect(dbState.updateCount).toBe(1);
    expect((writtenNode(0).config as Record<string, any>).llm_config.model).toBe('b');
  });

  it('lets an unresolvable node index through rather than guessing (add-then-patch batches)', async () => {
    const { room } = await setupRoom([ifElseNode()]);

    // Index 7 does not exist yet; the guard must not drop on a node it cannot resolve.
    const result = room.applyWorkflowPatches('user-1', [
      { op: 'add', path: '/workflow/nodes/-', value: legacyConditionalNode('route_2') },
      { op: 'add', path: '/workflow/nodes/1/config/conditional_config/routes/condition_1', value: 'x' },
    ]);

    expect(result.success).toBe(true);
    const saved = await flushAndCollect();
    expect(paths(saved)).toContain('/workflow/nodes/1/config/conditional_config/routes/condition_1');
  });
});

describe('§6.2 defence 2 — an invalid_patch batch is dropped, not retried forever', () => {
  it('a structurally invalid batch does not block every later save', async () => {
    vi.useFakeTimers();
    const { room } = await setupRoom([ifElseNode()]);

    // Two appliers disagreeing: applyPatchToObject happily creates the key in
    // memory, fast-json-patch (validate=true) cannot resolve it and rejects the
    // whole batch.
    room.applyWorkflowPatches('user-1', [
      { op: 'replace', path: '/workflow/metadata/no_such_key', value: 'x' },
    ]);

    await vi.advanceTimersByTimeAsync(2100);
    expect(dbState.updateCount).toBe(0); // rejected, as expected

    // A perfectly good edit arrives afterwards.
    room.applyWorkflowPatches('user-1', [
      { op: 'replace', path: '/workflow/nodes/0/name', value: 'Still Saving' },
    ]);

    await vi.advanceTimersByTimeAsync(2100);

    // If the failed batch had been re-queued, this flush would carry it again
    // and fail again — the room would never save anything for the rest of its life.
    expect(dbState.updateCount).toBe(1);
    expect(writtenNode(0).name).toBe('Still Saving');
  });
});

// ════════════════════════════════════════════════════════════════════════════
// Node-delete identity resolution.
// Was a characterization test pinning the index-shift bug; now asserts the
// same persisted outcome without constraining operation order. See
// brief-from-modulex/2026-08-04-conditional-node-split-RESPONSE.md (§4-B, §7).
// ════════════════════════════════════════════════════════════════════════════

describe('node delete cleans up correctly when the routing node sits AFTER the deleted node', () => {
  it('persists both the removal and cleanup by node identity', async () => {
    // The deleted node starts before the routing node. This used to require the
    // cleanup to precede removal so its array index would remain valid.
    const { socket, captured } = await setupRoom([plainNode('refund_flow'), ifElseNode()]);

    handleNodeDelete(socket, { type: 'node:delete', version: 0, payload: { nodeId: 'refund_flow' } });

    expect(captured.emitted.some((e) => e.event === 'error')).toBe(false);
    const saved = await flushAndCollect();

    // The batch reached the database.
    expect(dbState.updateCount).toBe(1);

    expect(findNodePatch(
      saved,
      'route_1',
      '/config/if_else_config/expression_branches/0/target',
    )).toMatchObject({ op: 'add', value: '' });
    expect(saved).toContainEqual({ op: 'remove_node', nodeId: 'refund_flow' });

    // Node removed, and the reference to it actually cleared.
    const nodes = dbState.lastWrittenSchema!.nodes as Array<Record<string, unknown>>;
    expect(nodes.length).toBe(1);
    expect(nodes[0].id).toBe('route_1');
    const cfg = (nodes[0].config as Record<string, any>).if_else_config;
    expect(cfg.expression_branches[0].target).toBe('');
    expect(cfg.routes.condition_1).toBe('');
  });

  it('batch delete of a node referenced by a later-indexed routing node also persists', async () => {
    const { socket } = await setupRoom([plainNode('refund_flow'), ifElseNode()]);

    handleBatch(socket, {
      type: 'batch',
      version: 0,
      payload: {
        operations: [
          { type: 'node:delete', version: 0, payload: { nodeId: 'refund_flow' } },
        ],
      },
    });

    await flushAndCollect();
    expect(dbState.updateCount).toBe(1);
    const nodes = dbState.lastWrittenSchema!.nodes as Array<Record<string, unknown>>;
    expect(nodes.length).toBe(1);
    expect(((nodes[0].config as Record<string, any>).if_else_config).routes.condition_1).toBe('');
  });
});
