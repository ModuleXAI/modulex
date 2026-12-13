import { describe, test, expect } from "bun:test";
import {
  CANONICAL_OPERATORS,
  UNARY_OPERATORS,
  effectiveRoutingType,
  effectiveRoutingTypeOf,
  isBranchRoutingType,
  isLoopType,
  isRoutingType,
  isUnaryOperator,
  loopConfigOf,
  loopConfigPatch,
  normalizeOperator,
  readRoutingConfig,
  routingConfigKey,
  routingConfigPatch,
} from "./routing-node";

describe("routingConfigKey", () => {
  test("maps each type to the key that owns its routing config", () => {
    expect(routingConfigKey("if_else")).toBe("if_else_config");
    expect(routingConfigKey("llm_router")).toBe("llm_router_config");
    expect(routingConfigKey("loop")).toBe("loop_config");
    expect(routingConfigKey("conditional")).toBe("conditional_config");
  });

  test("returns null for a non-routing type", () => {
    expect(routingConfigKey("llm")).toBeNull();
    expect(routingConfigKey(undefined)).toBeNull();
    expect(isRoutingType("tool")).toBe(false);
  });
});

describe("type predicates", () => {
  test("if_else and llm_router are branch-routing regardless of config", () => {
    expect(isBranchRoutingType("if_else")).toBe(true);
    expect(isBranchRoutingType("llm_router")).toBe(true);
    expect(isLoopType("loop")).toBe(true);
  });

  test("a legacy conditional is classified by its condition_type", () => {
    expect(isBranchRoutingType("conditional", { condition_type: "expression" })).toBe(true);
    expect(isBranchRoutingType("conditional", { condition_type: "llm" })).toBe(true);
    expect(isBranchRoutingType("conditional", { condition_type: "loop" })).toBe(false);
    expect(isLoopType("conditional", { condition_type: "loop" })).toBe(true);
    expect(isLoopType("conditional", { condition_type: "expression" })).toBe(false);
  });

  test("a legacy conditional with no condition_type defaults to branch routing", () => {
    expect(isBranchRoutingType("conditional", {})).toBe(true);
    expect(isLoopType("conditional", {})).toBe(false);
  });

  test("non-routing types are neither", () => {
    expect(isBranchRoutingType("llm", {})).toBe(false);
    expect(isLoopType("llm", {})).toBe(false);
  });
});

// Display and inspector selection only — never what gets serialised.
describe("effectiveRoutingType", () => {
  test("presents a pre-split conditional as the split type it behaves like", () => {
    expect(effectiveRoutingType("conditional", { condition_type: "expression" })).toBe("if_else");
    expect(effectiveRoutingType("conditional", { condition_type: "llm" })).toBe("llm_router");
    expect(effectiveRoutingType("conditional", { condition_type: "loop" })).toBe("loop");
  });

  test("an absent condition_type has always meant expression", () => {
    expect(effectiveRoutingType("conditional", {})).toBe("if_else");
    expect(effectiveRoutingType("conditional", undefined)).toBe("if_else");
  });

  test("is identity for every already-split and non-routing type", () => {
    for (const type of ["if_else", "llm_router", "loop", "llm", "agent", "tool", "start"]) {
      expect(effectiveRoutingType(type, {})).toBe(type);
    }
  });

  test("reads the config off a whole node, in any shape", () => {
    expect(
      effectiveRoutingTypeOf({ data: { nodeType: "conditional", conditional_config: { condition_type: "llm" } } })
    ).toBe("llm_router");
    expect(
      effectiveRoutingTypeOf({ type: "conditional", config: { conditional_config: { condition_type: "loop" } } })
    ).toBe("loop");
    expect(effectiveRoutingTypeOf({ type: "conditional", conditional_config: { condition_type: "loop" } })).toBe("loop");
  });

  test("never changes how a node is written — the patch key follows the REAL type", () => {
    const legacy = { condition_type: "llm", routes: {} };
    // Presented as llm_router, still serialised under conditional_config.
    expect(effectiveRoutingType("conditional", legacy)).toBe("llm_router");
    expect(routingConfigPatch("conditional", legacy, { routes: { a: "b" } })).toEqual({
      conditional_config: { condition_type: "llm", routes: { a: "b" } },
    });
    expect(loopConfigPatch("conditional", { condition_type: "loop" }, { loop_id: "L" })).toEqual({
      conditional_config: { condition_type: "loop", loop_config: { loop_id: "L" } },
    });
  });
});

describe("readRoutingConfig", () => {
  test("reads the ReactFlow shape (node.data)", () => {
    expect(readRoutingConfig({ data: { nodeType: "if_else", if_else_config: { a: 1 } } })).toEqual({ a: 1 });
  });

  test("reads the REST shape (node.config)", () => {
    expect(readRoutingConfig({ type: "llm_router", config: { llm_router_config: { a: 2 } } })).toEqual({ a: 2 });
  });

  test("reads the WebSocket shape (node root)", () => {
    expect(readRoutingConfig({ type: "loop", loop_config: { a: 3 } })).toEqual({ a: 3 });
  });

  test("returns undefined for a non-routing node", () => {
    expect(readRoutingConfig({ type: "llm", config: { llm_config: {} } })).toBeUndefined();
  });
});

describe("loopConfigOf", () => {
  test("a loop node's loop_config IS the LoopConfig", () => {
    expect(loopConfigOf({ type: "loop", config: { loop_config: { loop_id: "L" } } })).toEqual({ loop_id: "L" });
  });

  test("a legacy conditional keeps it one level deeper", () => {
    expect(
      loopConfigOf({
        type: "conditional",
        config: { conditional_config: { condition_type: "loop", loop_config: { loop_id: "L" } } },
      })
    ).toEqual({ loop_id: "L" });
  });

  test("never double-unwraps — the flat shape has no nested loop_config", () => {
    const cfg = loopConfigOf({ data: { nodeType: "loop", loop_config: { loop_id: "L" } } }) as any;
    expect(cfg.loop_config).toBeUndefined();
  });

  test("returns undefined for a branch node", () => {
    expect(loopConfigOf({ type: "if_else", config: { if_else_config: {} } })).toBeUndefined();
  });
});

describe("write patches", () => {
  test("routingConfigPatch merges under the type's own key", () => {
    expect(routingConfigPatch("if_else", { routes: {} }, { default_target: "x" })).toEqual({
      if_else_config: { routes: {}, default_target: "x" },
    });
  });

  test("routingConfigPatch preserves a legacy node's condition_type", () => {
    expect(routingConfigPatch("conditional", { condition_type: "llm" }, { routes: { a: "b" } })).toEqual({
      conditional_config: { condition_type: "llm", routes: { a: "b" } },
    });
  });

  test("loopConfigPatch writes flat for a loop node", () => {
    expect(loopConfigPatch("loop", { loop_id: "old" }, { loop_id: "new" })).toEqual({
      loop_config: { loop_id: "new" },
    });
  });

  test("loopConfigPatch re-nests for a legacy conditional", () => {
    expect(loopConfigPatch("conditional", { condition_type: "loop" }, { loop_id: "new" })).toEqual({
      conditional_config: { condition_type: "loop", loop_config: { loop_id: "new" } },
    });
  });
});

describe("comparison operators", () => {
  test("exposes exactly the canonical 15", () => {
    expect(CANONICAL_OPERATORS).toHaveLength(15);
    expect(CANONICAL_OPERATORS.map((o) => o.value)).toEqual([
      "equals",
      "not_equals",
      "contains",
      "not_contains",
      "greater_than",
      "less_than",
      "greater_than_or_equal",
      "less_than_or_equal",
      "starts_with",
      "ends_with",
      "matches_regex",
      "is_empty",
      "is_not_empty",
      "is_true",
      "is_false",
    ]);
  });

  test("marks exactly the four unary operators", () => {
    expect(UNARY_OPERATORS).toEqual(["is_empty", "is_not_empty", "is_true", "is_false"]);
    expect(isUnaryOperator("is_empty")).toBe(true);
    expect(isUnaryOperator("contains")).toBe(false);
  });

  test("normalises the legacy trailing-s spellings a stored graph may carry", () => {
    expect(normalizeOperator("greater_than_or_equals")).toBe("greater_than_or_equal");
    expect(normalizeOperator("less_than_or_equals")).toBe("less_than_or_equal");
  });

  test("leaves canonical spellings alone and defaults an absent operator", () => {
    expect(normalizeOperator("contains")).toBe("contains");
    expect(normalizeOperator(undefined)).toBe("equals");
  });
});
