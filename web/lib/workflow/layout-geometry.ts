// Mirror of py/app/services/workflow_layout_geometry.py. Keep names and values
// aligned so server placement and rendered handles share one geometry contract.

export const NODE_WIDTH = 250;
export const MEMBER_NODE_WIDTH = 180;
export const NODE_MIN_HEIGHT = 100;
export const NODE_MIN_WIDTH = 120;
export const NODE_HEADER_HEIGHT = 40;
export const NODE_ROW_HEIGHT = 29;

export const PORT_DEFAULT_Y = 20;
export const PORT_ERROR_FROM_BOTTOM = 17;
export const PORT_BRANCH_START_Y = 59;
export const PORT_BRANCH_ROW_STEP = 28;
export const PORT_SUBFLOW_START_Y = 80;

export const CONTAINER_HEADER_HEIGHT = 50;
export const CONTAINER_MIN_WIDTH = 400;
export const CONTAINER_MIN_HEIGHT = 200;
export const CONTAINER_PADDING_X = 180;
export const CONTAINER_PADDING_Y = 100;
export const CONTAINER_CLEARANCE_Y = 120;

export const LAYER_SPACING_X = 180;
export const NODE_SPACING_Y = 80;
export const ROOT_PADDING_X = 150;
export const ROOT_PADDING_Y = 150;
export const OVERLAP_MARGIN = 30;
export const MAX_OVERLAP_PASSES = 20;

export const EST_ROW_HEIGHT = 45;
export const EST_BOTTOM_PADDING = 20;
export const EST_MAX_HEIGHT = 350;

export const NON_GRAPH_NODE_TYPES: ReadonlySet<string> = new Set(["note"]);
export const CONTAINER_NODE_TYPES: ReadonlySet<string> = new Set(["loop"]);

export function estimate_height(visibleRows: number): number {
  const raw = NODE_HEADER_HEIGHT + visibleRows * EST_ROW_HEIGHT + EST_BOTTOM_PADDING;
  return Math.max(NODE_MIN_HEIGHT, Math.min(raw, EST_MAX_HEIGHT));
}

// Python's round() is half-to-even, and spread_offset lands on an exact .5 for
// common cases (250px node, 3 ports → 62.5). Math.round would answer 63 where the
// layout engine answers 62, which is the per-pixel drift this whole file exists
// to prevent.
function roundHalfEven(value: number): number {
  const floor = Math.floor(value);
  const remainder = value - floor;
  if (remainder > 0.5) return floor + 1;
  if (remainder < 0.5) return floor;
  return floor % 2 === 0 ? floor : floor + 1;
}

/** Position of one port among `count` evenly spread along an edge of length `extent`. */
export function spread_offset(index: number, count: number, extent: number): number {
  return roundHalfEven((extent * (index + 1)) / (count + 1));
}

export interface PortOffsetOptions {
  orientation?: string;
  nodeWidth?: number;
  portCount?: number;
}

/**
 * Where an outgoing edge leaves its source, as an offset ALONG the edge it sits on.
 * Horizontal ports sit on the right edge, so the offset runs from the top; vertical
 * ports sit on the bottom edge, so it runs from the left. A different axis, not a
 * different number — reusing the horizontal answer is what misplaced every vertical port.
 */
export function source_port_offset(
  port: string,
  nodeHeight: number,
  branchIndex = 0,
  {
    orientation = "horizontal",
    nodeWidth = NODE_WIDTH,
    portCount = 1,
  }: PortOffsetOptions = {},
): number {
  if (orientation === "vertical") {
    return spread_offset(branchIndex, portCount, nodeWidth);
  }
  if (port === "error") {
    return Math.max(0, nodeHeight - PORT_ERROR_FROM_BOTTOM);
  }
  if (port === "body") {
    return PORT_SUBFLOW_START_Y;
  }
  if (port === "out" || port === "exit" || port === "in") {
    return PORT_DEFAULT_Y;
  }
  return PORT_BRANCH_START_Y + branchIndex * PORT_BRANCH_ROW_STEP;
}

/** Where an incoming edge arrives. One input, so vertical means the centre of the top edge. */
export function target_port_offset(
  _port = "in",
  { orientation = "horizontal", nodeWidth = NODE_WIDTH }: Omit<PortOffsetOptions, "portCount"> = {},
): number {
  if (orientation === "vertical") {
    return spread_offset(0, 1, nodeWidth);
  }
  return PORT_DEFAULT_Y;
}

export const estimateHeight = estimate_height;
export const spreadOffset = spread_offset;
export const sourcePortOffset = source_port_offset;
export const targetPortOffset = target_port_offset;
