import { describe, test, expect } from "bun:test";
import {
  START_NODE_ID,
  START_X_OFFSET,
  calculateStartPosition,
  createStartNode,
  startPositionForSave,
} from "./start-node";

// Minimal ReactFlow-node shape; the helpers only read id + position.{x,y}.
const node = (id: string, x: number, y: number) =>
  ({ id, position: { x, y }, data: {} } as any);

describe("calculateStartPosition", () => {
  test("returns the stored position verbatim when finite (no rounding)", () => {
    const stored = { x: -42, y: 17 };
    expect(calculateStartPosition([node("a", 500, 500)], stored)).toEqual(stored);
  });

  test("preserves fractional stored coordinates", () => {
    const stored = { x: -10.5, y: 88.25 };
    expect(calculateStartPosition([node("a", 300, 300)], stored)).toEqual(stored);
  });

  test("derives minX - START_X_OFFSET at the leftmost node's y when absent", () => {
    const nodes = [node("a", 400, 120), node("b", 250, 999), node("c", 700, 40)];
    expect(calculateStartPosition(nodes)).toEqual({ x: 250 - START_X_OFFSET, y: 999 });
  });

  test("keeps the -200 offset in lockstep with the backend composer", () => {
    expect(START_X_OFFSET).toBe(200);
    expect(calculateStartPosition([node("a", 0, 0)])).toEqual({ x: -200, y: 0 });
  });

  test("ignores an existing __start__ node when deriving", () => {
    const nodes = [node(START_NODE_ID, -9999, 5), node("a", 300, 60)];
    expect(calculateStartPosition(nodes)).toEqual({ x: 100, y: 60 });
  });

  test("falls back to {100,200} with no regular nodes", () => {
    expect(calculateStartPosition([])).toEqual({ x: 100, y: 200 });
    expect(calculateStartPosition([node(START_NODE_ID, 1, 1)])).toEqual({ x: 100, y: 200 });
  });

  test("derives when stored coordinates are NaN or Infinity", () => {
    const nodes = [node("a", 500, 50)];
    const derived = { x: 500 - START_X_OFFSET, y: 50 };
    expect(calculateStartPosition(nodes, { x: NaN, y: 10 })).toEqual(derived);
    expect(calculateStartPosition(nodes, { x: 10, y: Infinity })).toEqual(derived);
    expect(calculateStartPosition(nodes, { x: -Infinity, y: -Infinity })).toEqual(derived);
  });
});

describe("createStartNode", () => {
  test("builds a draggable synthetic start node at the stored position", () => {
    const stored = { x: 12, y: 34 };
    const start = createStartNode([node("a", 800, 800)], [], {}, stored);
    expect(start.id).toBe(START_NODE_ID);
    expect(start.type).toBe("start");
    expect(start.draggable).toBe(true);
    expect(start.position).toEqual(stored);
  });

  test("derives the position when none is stored", () => {
    const start = createStartNode([node("a", 600, 90)], [], {});
    expect(start.position).toEqual({ x: 600 - START_X_OFFSET, y: 90 });
  });

  test("threads inputParameters onto node.data", () => {
    const start = createStartNode([], [], { topic: { value: "x", type: "string" } });
    expect((start.data as any).inputParameters).toEqual({ topic: { value: "x", type: "string" } });
  });
});

describe("startPositionForSave", () => {
  test("rounds a live position to integers", () => {
    expect(startPositionForSave(node("__start__", -37.6, 88.2))).toEqual({ x: -38, y: 88 });
  });

  test("returns undefined when the node is missing", () => {
    expect(startPositionForSave(undefined)).toBeUndefined();
    expect(startPositionForSave(null)).toBeUndefined();
  });

  test("returns undefined for non-finite coordinates", () => {
    expect(startPositionForSave(node("__start__", NaN, 0))).toBeUndefined();
    expect(startPositionForSave(node("__start__", 0, Infinity))).toBeUndefined();
  });
});

// Release-gate, at the layer this repo can unit-test: prove that a dragged
// START position survives the save → reload round-trip via the shared helpers,
// and that a legacy workflow (no stored position) loads at the derived spot
// without error.
describe("drag → save → reload round-trip", () => {
  test("stored position survives and wins over the derive", () => {
    const dragged = node("__start__", -37.6, 88.2);
    // save side (getDBSchema / WS persist)
    const persisted = startPositionForSave(dragged);
    expect(persisted).toEqual({ x: -38, y: 88 });

    // reload side (transform passthrough → createStartNode), with the regular
    // nodes elsewhere — the stored value must beat the -200 derivation.
    const regular = [node("a", 4000, 4000)];
    const reloaded = createStartNode(regular, [], {}, persisted);
    expect(reloaded.position).toEqual({ x: -38, y: 88 });
  });

  test("legacy workflow (no start_position) loads at the derived position, no throw", () => {
    const regular = [node("a", 320, 64), node("b", 540, 64)];
    expect(() => createStartNode(regular, [], {}, undefined)).not.toThrow();
    expect(createStartNode(regular, [], {}, undefined).position).toEqual({
      x: 320 - START_X_OFFSET,
      y: 64,
    });
    // empty new workflow stays safe too
    expect(createStartNode([], [], {}, undefined).position).toEqual({ x: 100, y: 200 });
  });
});
