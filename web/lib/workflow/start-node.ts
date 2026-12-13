import type { Node as FlowNode, Edge as FlowEdge } from "@xyflow/react";

export const START_NODE_ID = "__start__";

// Horizontal gap between the leftmost real node and the derived START position.
// MUST stay in sync with the backend composer's `_START_X_OFFSET = 200` so a
// composer-set start and an FE-derived start land in the same spot. If you
// change this, tell the backend engineer.
export const START_X_OFFSET = 200;

export type StartPosition = { x: number; y: number };

// Read the stored START position when present and finite; otherwise derive it
// as "START_X_OFFSET px left of the leftmost node" (today's behaviour). Old
// workflows have no stored position, so they keep deriving until first drag.
export function calculateStartPosition(
  nodes: FlowNode[],
  stored?: StartPosition | null
): StartPosition {
  if (stored && Number.isFinite(stored.x) && Number.isFinite(stored.y)) {
    return { x: stored.x, y: stored.y };
  }

  const regularNodes = nodes.filter(node => node.id !== START_NODE_ID);

  if (regularNodes.length === 0) {
    return { x: 100, y: 200 };
  }

  const minX = Math.min(...regularNodes.map(n => n.position.x));
  const leftmostNode = regularNodes.find(n => n.position.x === minX)!;

  return {
    x: minX - START_X_OFFSET,
    y: leftmostNode.position.y,
  };
}

// Build the synthetic START node. `stored` is the persisted position read from
// `workflow_schema.start_position`; when absent the position is derived.
export function createStartNode(
  regularNodes: FlowNode[],
  _edges: FlowEdge[], // kept for call-site compatibility; not used
  inputParameters: Record<string, any> = {},
  stored?: StartPosition | null
): FlowNode {
  const startPosition = calculateStartPosition(regularNodes, stored);

  return {
    id: START_NODE_ID,
    type: "start",
    position: startPosition,
    draggable: true,
    selectable: true,
    data: {
      label: "Start",
      description: "Workflow entry point",
      nodeType: "start",
      handles: { target: false, source: true },
      inputParameters,
    },
  };
}

// Round + finite-guard a START node's live position for persistence. Returns
// undefined when there is no node or the coordinates aren't finite, so callers
// can spread it conditionally and never write a malformed `start_position`.
export function startPositionForSave(
  startNode: { position: { x: number; y: number } } | null | undefined
): StartPosition | undefined {
  if (!startNode) return undefined;
  const { x, y } = startNode.position;
  if (!Number.isFinite(x) || !Number.isFinite(y)) return undefined;
  return { x: Math.round(x), y: Math.round(y) };
}
