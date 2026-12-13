import { describe, test, expect } from "bun:test";
import { buildWorkflowExportJson } from "./export-workflow";

const node = (over: any = {}) =>
  ({ id: "n1", type: "llm", position: { x: 10.6, y: 20.2 }, data: { nodeType: "llm", label: "Step", description: "d" }, ...over } as any);

describe("buildWorkflowExportJson", () => {
  test("carries the workflow name into metadata and fixes entry_point", () => {
    const out = buildWorkflowExportJson([], [], "My Flow");
    expect(out.workflow.metadata.name).toBe("My Flow");
    expect(out.workflow.entry_point).toBe("__start__");
    expect(out.stream).toBe(true);
  });

  test("maps a node, rounding position and preferring data.nodeType over type", () => {
    const out = buildWorkflowExportJson([node()], [], "F");
    const n = out.workflow.nodes[0];
    expect(n).toMatchObject({ id: "n1", type: "llm", name: "Step", description: "d", x: 11, y: 20 });
  });

  test("spreads only the config blocks that are present", () => {
    const out = buildWorkflowExportJson([node({ data: { nodeType: "tool", tool_config: { k: 1 } } })], [], "F");
    const n: any = out.workflow.nodes[0];
    expect(n.tool_config).toEqual({ k: 1 });
    expect("llm_config" in n).toBe(false);
  });

  test("maps edges with a null condition", () => {
    const out = buildWorkflowExportJson([], [{ id: "e", source: "a", target: "b" } as any], "F");
    expect(out.workflow.edges[0]).toEqual({ source: "a", target: "b", condition: null });
  });
});
