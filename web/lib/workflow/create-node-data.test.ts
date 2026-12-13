import { describe, test, expect } from "bun:test";
import { createDefaultNodeData, nodeConfigForSync } from "./create-node-data";
import { ADDABLE_NODE_TYPES, AUTHOR_SPLIT_NODE_TYPES } from "./node-type-meta";
import type { BuilderDetailsResponse } from "@/lib/drafts/types";

const create = (type: string) => createDefaultNodeData(type, null);

describe("authoring guard", () => {
  test("authors the backend-native routing and container types", () => {
    expect(AUTHOR_SPLIT_NODE_TYPES).toBe(true);
    expect(create("if_else").nodeType).toBe("if_else");
    expect(create("llm_router").nodeType).toBe("llm_router");
    expect(create("loop").nodeType).toBe("loop");
  });

  test("a loop default does not author legacy body endpoints", () => {
    const config = create("loop").loop_config as any;
    expect(config.mode).toBe("for");
    expect(config.max_iterations).toBe(100);
    expect(config.body_target).toBeUndefined();
    expect(config.body_end).toBeUndefined();
    expect(config.parallel).toBeUndefined();
  });

  test("parallel is no longer creatable and authors no config", () => {
    expect(ADDABLE_NODE_TYPES).not.toContain("parallel");
    expect(create("parallel").parallel_config).toBeUndefined();
  });

  test("the palette label survives the downgrade", () => {
    expect(create("if_else").label).toBe("If / Else");
    expect(create("llm_router").label).toBe("LLM Router");
    expect(create("loop").label).toBe("Loop");
  });

  test("non-routing types are untouched", () => {
    expect(create("llm").nodeType).toBe("llm");
    expect(create("knowledge").nodeType).toBe("knowledge");
  });
});

// Both are backend hard-rejects after the split, and the served default_schema
// does not satisfy either — so the seed has to come from here.
describe("seeded shapes the backend will not reject", () => {
  test("if_else seeds exactly one expression branch", () => {
    const config = create("if_else").if_else_config as any;
    expect(config.expression_branches).toHaveLength(1);
    expect(config.expression_branches[0].operator).toBe("equals");
  });

  test("llm_router seeds a non-empty routes map", () => {
    const config = create("llm_router").llm_router_config as any;
    expect(Object.keys(config.routes).length).toBeGreaterThan(0);
  });
});

describe("nodeConfigForSync", () => {
  test("picks up the native if_else_config", () => {
    expect(nodeConfigForSync(create("if_else"))).toHaveProperty("if_else_config");
  });

  test("carries the split keys once they are authored", () => {
    const synced = nodeConfigForSync({
      if_else_config: { a: 1 },
      llm_router_config: { b: 2 },
      loop_config: { c: 3 },
      parallel_config: { d: 4 },
      label: "ignored",
    });
    expect(synced).toEqual({
      if_else_config: { a: 1 },
      llm_router_config: { b: 2 },
      loop_config: { c: 3 },
      parallel_config: { d: 4 },
    });
  });

  test("carries metadata-served config keys without a per-type allowlist", () => {
    const synced = nodeConfigForSync({
      evaluator_config: { source: "{{input}}" },
      wait_config: { seconds: 5 },
      response_config: { status_code: 200 },
      label: "ignored",
    });
    expect(synced).toEqual({
      evaluator_config: { source: "{{input}}" },
      wait_config: { seconds: 5 },
      response_config: { status_code: 200 },
    });
  });
});

describe("served node defaults", () => {
  const builderDetails = {
    node_types: {
      note: {
        label: "Note",
        description: "Annotation",
        connectable: false,
        executes: false,
        default_schema: { nodeType: "note", note_config: { text: "", color: null } },
      },
      response: {
        label: "Response",
        description: "Terminal response",
        terminal: true,
        default_schema: { nodeType: "response", response_config: { status_code: 200 } },
      },
      manual_trigger: {
        label: "Manual",
        description: "Manual entry",
        category: "trigger",
        is_entry_point: true,
        default_schema: { nodeType: "manual_trigger", manual_trigger_config: { enabled: true } },
      },
      wait: {
        label: "Wait",
        description: "Pause",
        default_schema: { nodeType: "wait", wait_config: { seconds: 5 } },
      },
    },
  } as unknown as BuilderDetailsResponse;

  test("derives handle capabilities from served metadata", () => {
    expect(createDefaultNodeData("note", builderDetails).handles).toEqual({ target: false, source: false });
    expect(createDefaultNodeData("response", builderDetails).handles).toEqual({ target: true, source: false });
    expect(createDefaultNodeData("manual_trigger", builderDetails).handles).toEqual({ target: false, source: true });
    expect(createDefaultNodeData("wait", builderDetails).handles).toEqual({ target: true, source: true });
  });

  test("deep-clones nested defaults for each node", () => {
    const first = createDefaultNodeData("wait", builderDetails);
    const second = createDefaultNodeData("wait", builderDetails);
    (first.wait_config as { seconds: number }).seconds = 10;
    expect(second.wait_config).toEqual({ seconds: 5 });
  });
});
