import { describe, expect, test } from "bun:test";
import {
  isBackEdge,
  normalizePortOrientation,
  orientationForConnectedNode,
  orientationForCreatedNode,
  sourcePortSide,
  targetPortSide,
} from "./port-orientation";

const node = (orientation?: unknown) => ({ data: { port_orientation: orientation } });

describe("normalizePortOrientation", () => {
  test("only the literal 'vertical' is vertical", () => {
    expect(normalizePortOrientation("vertical")).toBe("vertical");
    expect(normalizePortOrientation("horizontal")).toBe("horizontal");
    expect(normalizePortOrientation("diagonal")).toBe("horizontal");
    expect(normalizePortOrientation(undefined)).toBe("horizontal");
    expect(normalizePortOrientation(null)).toBe("horizontal");
  });
});

describe("case A — the drag created the node", () => {
  test("a node created from a vertical source inherits vertical", () => {
    expect(orientationForCreatedNode(node("vertical"))).toBe("vertical");
  });

  test("a node created from a horizontal source inherits horizontal", () => {
    expect(orientationForCreatedNode(node("horizontal"))).toBe("horizontal");
  });

  test("no source at all — palette drop, or a source since deleted — stays horizontal", () => {
    expect(orientationForCreatedNode(undefined)).toBe("horizontal");
    expect(orientationForCreatedNode(null)).toBe("horizontal");
    expect(orientationForCreatedNode({ data: null })).toBe("horizontal");
  });
});

describe("which side an edge leaves from and arrives at", () => {
  test("a horizontal node keeps right→left", () => {
    expect(sourcePortSide("horizontal")).toBe("right");
    expect(targetPortSide("horizontal")).toBe("left");
  });

  test("a vertical node departs from its bottom and arrives at its top", () => {
    expect(sourcePortSide("vertical")).toBe("bottom");
    expect(targetPortSide("vertical")).toBe("top");
  });

  test("each end is decided by its own node, so a mixed pair is bottom→left", () => {
    expect(sourcePortSide("vertical")).toBe("bottom");
    expect(targetPortSide("horizontal")).toBe("left");
  });

  test("the loop handles keep their fixed sides whatever the orientation", () => {
    expect(sourcePortSide("vertical", "loop-body")).toBe("top");
    expect(sourcePortSide("horizontal", "loop-body")).toBe("top");
    expect(targetPortSide("vertical", "loop-cycle")).toBe("top");
    expect(targetPortSide("horizontal", "loop-cycle")).toBe("top");
  });

  test("an unset orientation is horizontal, not undefined", () => {
    expect(sourcePortSide(undefined)).toBe("right");
    expect(targetPortSide(null)).toBe("left");
  });
});

describe("isBackEdge follows the axis the flow runs along", () => {
  const horizontal = (x: number, y: number) => ({ x, y, port_orientation: "horizontal" });
  const vertical = (x: number, y: number) => ({ x, y, port_orientation: "vertical" });

  test("a horizontal edge going right is forward", () => {
    expect(isBackEdge(horizontal(0, 0), horizontal(300, 0))).toBe(false);
  });

  test("a horizontal edge going left is a back edge", () => {
    expect(isBackEdge(horizontal(300, 0), horizontal(0, 0))).toBe(true);
  });

  test("a vertical edge going down is forward", () => {
    expect(isBackEdge(vertical(0, 0), vertical(0, 300))).toBe(false);
  });

  test("a vertical edge going up is still a back edge", () => {
    // Not "vertical means always bezier" — a loop back UP wants the orthogonal
    // routing for the same reason a horizontal one going left does.
    expect(isBackEdge(vertical(0, 300), vertical(0, 0))).toBe(true);
  });

  test("equal coordinates are not a back edge on either axis", () => {
    expect(isBackEdge(horizontal(120, 0), horizontal(120, 400))).toBe(false);
    expect(isBackEdge(vertical(0, 120), vertical(400, 120))).toBe(false);
  });

  // The reported symptom: a successor stacked below its source drifts a few
  // pixels left, the x-only test calls it a loop-back, and the edge renders
  // stepped instead of curved.
  test("a downward edge that drifts left is forward when the source is vertical", () => {
    expect(isBackEdge(vertical(200, 0), vertical(188, 300))).toBe(false);
    expect(isBackEdge(horizontal(200, 0), horizontal(188, 300))).toBe(true);
  });

  test("the source decides the axis, not the target", () => {
    expect(isBackEdge(vertical(200, 0), horizontal(188, 300))).toBe(false);
    expect(isBackEdge(horizontal(0, 300), vertical(300, 0))).toBe(false);
  });

  test("a missing endpoint is never a back edge", () => {
    expect(isBackEdge(undefined, horizontal(0, 0))).toBe(false);
    expect(isBackEdge(horizontal(0, 0), null)).toBe(false);
  });
});

describe("case B — the node already existed", () => {
  test("an existing node keeps its own orientation, whatever connects to it", () => {
    expect(orientationForConnectedNode(node("vertical"))).toBe("vertical");
    expect(orientationForConnectedNode(node("horizontal"))).toBe("horizontal");
  });

  test("connecting a vertical source to a horizontal target does not flip the target", () => {
    const source = node("vertical");
    const target = node("horizontal");
    expect(orientationForConnectedNode(target)).toBe("horizontal");
    // and the rule is not symmetric with case A — that asymmetry IS the feature
    expect(orientationForCreatedNode(source)).toBe("vertical");
  });
});
