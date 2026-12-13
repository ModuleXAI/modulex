import type { WorkflowOperation } from '../services/workflowService.js';

/**
 * Build the JSON Patch operation(s) for moving a single node by id — handling
 * both regular nodes and the virtual START node (`__start__`).
 *
 * `__start__` is never in `nodes[]`, so its canvas position lives at the flat,
 * top-level `workflow.start_position`. We emit a SINGLE `add` of the whole
 * `{x, y}` object rather than two leaf `replace`s, because:
 *   - The DB-persist applier runs `fast-json-patch` with validate=true. A
 *     `replace` on `/workflow/start_position/x` throws OPERATION_PATH_UNRESOLVABLE
 *     when `start_position` does not yet exist (the common first-drag case),
 *     which fails the entire patch batch → nothing persists.
 *   - `add` to an object member creates-or-replaces it (valid whether or not it
 *     exists) and works in both the in-memory applier (auto-creates) and
 *     fast-json-patch.
 *
 * Regular nodes keep the existing two-`replace` shape relative to the node id.
 * `replace` is deliberate here and should stay: `x` and `y` are the only node
 * fields the backend's NodeDefinition actually requires, so a missing one is a
 * genuine invariant violation worth failing on — unlike `name`/`description`/
 * `enabled`/`config`, which are optional server-side and therefore use `add`
 * (see the rules above `applyPatches` in services/workflowService.ts).
 *
 * Returns `[]` for non-finite coordinates. Unknown ids intentionally remain in
 * the operation stream and resolve to a no-op under the database row lock.
 */
export function buildMovePatches(
  nodeId: string,
  position: { x: number; y: number }
): WorkflowOperation[] {
  const x = Math.round(position.x);
  const y = Math.round(position.y);
  if (!Number.isFinite(x) || !Number.isFinite(y)) return [];

  if (nodeId === '__start__') {
    return [{ op: 'add', path: '/workflow/start_position', value: { x, y } }];
  }

  return [
    {
      op: 'update_node',
      nodeId,
      patch: { op: 'replace', path: '/x', value: x },
    },
    {
      op: 'update_node',
      nodeId,
      patch: { op: 'replace', path: '/y', value: y },
    },
  ];
}
