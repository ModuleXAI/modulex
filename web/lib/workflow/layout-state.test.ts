import { describe, expect, test } from "bun:test";
import type { Node } from "@xyflow/react";
import {
  applyWorkflowLayout,
  measuredNodeHeights,
  measuredNodeWidths,
} from "./layout-state";

const nodes: Node[] = [
  {
    id: "loop",
    type: "loop",
    position: { x: 0, y: 0 },
    measured: { width: 400, height: 200 },
    data: { nodeType: "loop" },
  },
  {
    id: "child",
    type: "llm",
    parentId: "loop",
    extent: "parent",
    position: { x: 10, y: 20 },
    measured: { width: 250, height: 214 },
    data: { nodeType: "llm", parent_id: "loop" },
  },
];

describe("server workflow layout state", () => {
  test("sends DOM-measured heights and excludes the synthetic start node", () => {
    expect(measuredNodeHeights([
      ...nodes,
      { id: "__start__", position: { x: 0, y: 0 }, measured: { width: 1, height: 50 }, data: {} },
    ])).toEqual({ loop: 200, child: 214 });
  });

  test("sends DOM-measured widths and excludes the synthetic start node", () => {
    expect(measuredNodeWidths([
      ...nodes,
      { id: "__start__", position: { x: 0, y: 0 }, measured: { width: 1, height: 50 }, data: {} },
    ])).toEqual({ loop: 400, child: 250 });
  });

  test("applies relative child positions and server container sizes", () => {
    const result = applyWorkflowLayout(nodes, {
      positions: {
        loop: { x: 150, y: 150 },
        child: { x: 180, y: 100 },
      },
      container_sizes: { loop: { width: 860, height: 300 } },
    });

    expect(result[0]).toMatchObject({
      id: "loop",
      position: { x: 150, y: 150 },
      style: { width: 860, height: 300 },
    });
    expect(result[1]).toMatchObject({
      id: "child",
      parentId: "loop",
      position: { x: 180, y: 100 },
    });
  });
});
