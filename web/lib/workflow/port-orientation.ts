// One rule, stated once: creating a node is authorship, connecting to one is not.
//
// A node the user drags into being continues the direction of the flow it came
// from. A node that ALREADY sits on the canvas has a position, other edges, and a
// look its author chose — connecting to it must not silently change any of that,
// and flipping it would move its own edges too.
//
// The boundary is "did this drag create the node", not "was the picker open", so
// this lives beside node construction and nothing on the connect path may call it.

export type PortOrientation = "horizontal" | "vertical";

export function normalizePortOrientation(value: unknown): PortOrientation {
  return value === "vertical" ? "vertical" : "horizontal";
}

/**
 * Orientation for a node being created by a drag from `sourceNode`.
 * A missing source (palette drop, cancelled picker, deleted node) falls back to
 * horizontal rather than guessing.
 */
export function orientationForCreatedNode(
  sourceNode?: { data?: Record<string, unknown> | null } | null,
): PortOrientation {
  return normalizePortOrientation(sourceNode?.data?.port_orientation);
}

/**
 * Orientation an EXISTING node keeps when something connects to it — its own,
 * always. Present as a named function so the rule is greppable and a future
 * refactor has to delete an explicitly-named guarantee to break it.
 */
export function orientationForConnectedNode(
  targetNode?: { data?: Record<string, unknown> | null } | null,
): PortOrientation {
  return normalizePortOrientation(targetNode?.data?.port_orientation);
}

/** Which edge of the card a port sits on. Same strings as ReactFlow's Position. */
export type PortSide = "top" | "right" | "bottom" | "left";

/**
 * The side an edge leaves from, and the side it arrives at.
 *
 * This decides two things at once, which is why getting it wrong is visible: the
 * point the path anchors to, and the direction its bezier tangent departs in.
 * Assuming right→left made a vertical node's edge leave and arrive sideways, so
 * it hooked into a port it should have reached head-on.
 */
export function sourcePortSide(orientation: unknown, handleId?: string | null): PortSide {
  if (handleId === "loop-body") return "top";
  return normalizePortOrientation(orientation) === "vertical" ? "bottom" : "right";
}

export function targetPortSide(orientation: unknown, handleId?: string | null): PortSide {
  if (handleId === "loop-cycle") return "top";
  return normalizePortOrientation(orientation) === "vertical" ? "top" : "left";
}

interface PlacedNode {
  x: number;
  y: number;
  port_orientation?: unknown;
}

/**
 * Does this edge run backwards against the flow, and so want orthogonal routing
 * around the graph rather than a direct curve?
 *
 * The axis is whichever one the flow runs along, and that is decided by the
 * SOURCE node, because the edge leaves its output port. Testing x only assumes
 * every flow runs left-to-right — which is exactly the assumption vertical
 * orientation exists to break, and it misread an ordinary downward edge as a
 * loop-back whenever the successor sat a few pixels to the left.
 *
 * Equal coordinates are not a back edge: two stacked nodes sharing an x must not
 * be classified by the horizontal rule. Strict `<` gives that for free.
 */
export function isBackEdge(source?: PlacedNode | null, target?: PlacedNode | null): boolean {
  if (!source || !target) return false;
  return normalizePortOrientation(source.port_orientation) === "vertical"
    ? target.y < source.y
    : target.x < source.x;
}
