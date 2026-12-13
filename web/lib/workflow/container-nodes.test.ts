import { describe, expect, test } from "bun:test";
import type { Node } from "@xyflow/react";
import {
  reparentNode,
  sortContainersFirst,
  unparentContainerMembers,
} from "./container-nodes";

const node = (overrides: Partial<Node>): Node => ({
  id: "node",
  type: "universal",
  position: { x: 0, y: 0 },
  data: { nodeType: "llm" },
  ...overrides,
});

describe("container node geometry", () => {
  test("sorts containers before their children while preserving stable order", () => {
    const child = node({ id: "child", parentId: "loop", data: { nodeType: "llm" } });
    const ordinary = node({ id: "ordinary" });
    const loop = node({ id: "loop", data: { nodeType: "loop" } });

    expect(sortContainersFirst([child, ordinary, loop]).map((item) => item.id)).toEqual([
      "loop",
      "child",
      "ordinary",
    ]);
  });

  test("converts absolute coordinates to parent-relative coordinates when parenting", () => {
    const parent = node({ id: "loop", position: { x: 100, y: 200 }, data: { nodeType: "loop" } });
    const child = node({ id: "child", position: { x: 160, y: 280 } });

    expect(reparentNode(child, parent, [parent, child])).toMatchObject({
      parentId: "loop",
      extent: "parent",
      position: { x: 60, y: 80 },
      data: { parent_id: "loop" },
    });
  });

  test("preserves absolute coordinates when a member is unparented", () => {
    const parent = node({ id: "loop", position: { x: 100, y: 200 }, data: { nodeType: "loop" } });
    const child = node({
      id: "child",
      parentId: "loop",
      extent: "parent",
      position: { x: 60, y: 80 },
      data: { nodeType: "llm", parent_id: "loop" },
    });

    const [unparented] = unparentContainerMembers([parent, child], "loop").filter(
      (item) => item.id === "child",
    );
    expect(unparented).toMatchObject({
      position: { x: 160, y: 280 },
      data: { parent_id: undefined },
    });
    expect(unparented.parentId).toBeUndefined();
    expect(unparented.extent).toBeUndefined();
  });
});
