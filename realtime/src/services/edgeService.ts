import type { EdgeSchema } from '../types/socket.js';

// REMOVED: aggregateEdgesForDB() and its DBEdge/ConditionalEdge/NormalEdge types.
//
// It collapsed a branch node's edges into a single `edge_type: 'conditional'` DB
// edge, and had no callers anywhere in src/ or tests/ — it had never run. Rather
// than teach dead code about if_else/llm_router/loop and leave something that
// looks maintained but is not, it is deleted here; git history has it if the
// aggregation is ever wanted. Note if it is revived: edges out of a branch node
// no longer decide routing at all (the backend reads the node config and
// replaces those edges with conditional edges), and a `loop` node must NOT be
// aggregated — it is intercepted separately during graph build.

/**
 * Check if edge would create a cycle (basic check)
 */
export function wouldCreateCycle(
  edges: EdgeSchema[],
  source: string,
  target: string
): boolean {
  // Simple check: if target can reach source, adding edge would create cycle
  const visited = new Set<string>();
  const queue = [target];

  while (queue.length > 0) {
    const current = queue.shift()!;
    if (current === source) return true;
    if (visited.has(current)) continue;
    visited.add(current);

    // Find all nodes this node points to
    for (const edge of edges) {
      if (edge.source === current) {
        queue.push(edge.target);
      }
    }
  }

  return false;
}
