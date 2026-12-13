import { describe, it, expect } from 'vitest';
import { normalizeSchemaToFlat } from '../src/services/workflowService.js';

// Regression for Brief §1: normalizeSchemaToFlat rebuilds a flat object from an
// explicit allowlist, so any key not named there is silently dropped before the
// DB write. start_position MUST survive that rebuild.
describe('normalizeSchemaToFlat — start_position preservation (Brief §1 blocker)', () => {
  const nestedWorkflow = {
    metadata: { name: 'W', description: '', version: '1.0.0', tags: [] },
    config: {},
    state_schema: { fields: {} },
    nodes: [],
    edges: [],
    entry_point: '__start__',
  };

  it('preserves start_position when flattening a nested { workflow: {...} } schema', () => {
    const flat = normalizeSchemaToFlat({
      workflow: { ...nestedWorkflow, start_position: { x: 42, y: 99 } },
    });

    expect(flat.start_position).toEqual({ x: 42, y: 99 });
    // sanity: the rebuild still produced a flat shape
    expect(flat.nodes).toEqual([]);
    expect(flat.entry_point).toBe('__start__');
    expect('workflow' in flat).toBe(false);
  });

  it('omits start_position when the nested workflow has none (old workflows)', () => {
    const flat = normalizeSchemaToFlat({ workflow: { ...nestedWorkflow } });
    expect('start_position' in flat).toBe(false);
  });

  it('keeps start_position on an already-flat schema (passthrough, no rebuild)', () => {
    const alreadyFlat = { ...nestedWorkflow, start_position: { x: 7, y: 8 } };
    const flat = normalizeSchemaToFlat({ ...alreadyFlat });
    expect(flat.start_position).toEqual({ x: 7, y: 8 });
  });
});
