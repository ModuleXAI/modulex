import { describe, it, expect } from 'vitest';
import { buildMovePatches } from '../src/handlers/movePatches.js';

describe('buildMovePatches', () => {
  it('emits a SINGLE add of the whole object for __start__', () => {
    const patches = buildMovePatches('__start__', { x: 120, y: 240 });

    expect(patches).toEqual([
      { op: 'add', path: '/workflow/start_position', value: { x: 120, y: 240 } },
    ]);
    // Critical: never a leaf replace on /workflow/start_position/x — that throws
    // under fast-json-patch validate=true when the field doesn't yet exist.
    expect(patches.every((p) => p.op === 'add')).toBe(true);
  });

  it('emits two node-relative updates addressed by id for a regular node', () => {
    const patches = buildMovePatches('node-a', { x: 10, y: 20 });

    expect(patches).toEqual([
      {
        op: 'update_node',
        nodeId: 'node-a',
        patch: { op: 'replace', path: '/x', value: 10 },
      },
      {
        op: 'update_node',
        nodeId: 'node-a',
        patch: { op: 'replace', path: '/y', value: 20 },
      },
    ]);
  });

  it('keeps an opaque node id for last-moment resolution', () => {
    expect(buildMovePatches('ghost', { x: 1, y: 2 })).toEqual([
      {
        op: 'update_node',
        nodeId: 'ghost',
        patch: { op: 'replace', path: '/x', value: 1 },
      },
      {
        op: 'update_node',
        nodeId: 'ghost',
        patch: { op: 'replace', path: '/y', value: 2 },
      },
    ]);
  });

  it('returns [] for non-finite coordinates (NaN / Infinity), both regular and __start__', () => {
    expect(buildMovePatches('__start__', { x: NaN, y: 5 })).toEqual([]);
    expect(buildMovePatches('__start__', { x: 5, y: Infinity })).toEqual([]);
    expect(buildMovePatches('node-a', { x: -Infinity, y: 5 })).toEqual([]);
    expect(buildMovePatches('node-a', { x: 5, y: NaN })).toEqual([]);
  });

  it('rounds coordinates to integers on the write side', () => {
    expect(buildMovePatches('__start__', { x: 120.6, y: 239.4 })).toEqual([
      { op: 'add', path: '/workflow/start_position', value: { x: 121, y: 239 } },
    ]);
    expect(buildMovePatches('node-a', { x: 10.2, y: 19.8 })).toEqual([
      {
        op: 'update_node',
        nodeId: 'node-a',
        patch: { op: 'replace', path: '/x', value: 10 },
      },
      {
        op: 'update_node',
        nodeId: 'node-a',
        patch: { op: 'replace', path: '/y', value: 20 },
      },
    ]);
  });
});
