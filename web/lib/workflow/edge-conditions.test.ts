import { describe, test, expect } from "bun:test";
import { buildExpressionCondition, buildLoopCondition } from "./edge-conditions";

const branch = (over: Partial<{ id: string; source: string; operator: string; value: string; target: string }> = {}) => ({
  id: "b",
  source: "x",
  operator: "equals",
  value: "v",
  target: "n1",
  ...over,
});

describe("buildExpressionCondition", () => {
  test("emits type 'expression' with one branch per targeted entry", () => {
    const c = buildExpressionCondition([branch(), branch({ target: "n2" })]);
    expect(c.type).toBe("expression");
    expect(c.branches).toHaveLength(2);
  });

  test("names branches condition_1, condition_2 in order", () => {
    const c = buildExpressionCondition([branch({ target: "a" }), branch({ target: "b" })]);
    expect(c.branches?.map((b: any) => b.name)).toEqual(["condition_1", "condition_2"]);
  });

  test("drops branches with empty target", () => {
    const c = buildExpressionCondition([branch({ target: "" }), branch({ target: "keep" })]);
    expect(c.branches).toHaveLength(1);
    expect(c.branches?.[0].target).toBe("keep");
  });

  test("maps known operators to their python expression", () => {
    const c = buildExpressionCondition([branch({ source: "age", operator: "greater_than", value: "18" })]);
    expect(c.branches?.[0].condition).toBe("int(state.get('age', 0)) > 18");
  });

  test("strips {{ }} reference syntax from source", () => {
    const c = buildExpressionCondition([branch({ source: "{{step1.out}}", operator: "equals", value: "ok" })]);
    expect(c.branches?.[0].condition).toBe("state.get('step1.out') == 'ok'");
  });

  test("throws on an unknown operator instead of silently emitting equality", () => {
    expect(() => buildExpressionCondition([branch({ source: "s", operator: "bogus", value: "v" })])).toThrow(
      /Unknown comparison operator: bogus/
    );
  });

  test("emits the canonical >= / <= spellings", () => {
    const c = buildExpressionCondition([branch({ source: "n", operator: "greater_than_or_equal", value: "3" })]);
    expect(c.branches?.[0].condition).toBe("int(state.get('n', 0)) >= 3");
  });

  test("normalises the legacy *_or_equals spellings rather than throwing", () => {
    const c = buildExpressionCondition([branch({ source: "n", operator: "less_than_or_equals", value: "3" })]);
    expect(c.branches?.[0].condition).toBe("int(state.get('n', 0)) <= 3");
  });

  test("supports matches_regex", () => {
    const c = buildExpressionCondition([branch({ source: "s", operator: "matches_regex", value: "^ok$" })]);
    expect(c.branches?.[0].condition).toBe("bool(re.search(r'^ok$', str(state.get('s', ''))))");
  });

  test("passes through default target and optional expression", () => {
    const c = buildExpressionCondition([branch()], "fallbackNode", "a > b");
    expect(c.default).toBe("fallbackNode");
    expect((c as any).expression).toBe("a > b");
  });

  test("omits the expression key when not provided", () => {
    const c = buildExpressionCondition([branch()]);
    expect("expression" in c).toBe(false);
  });
});

describe("buildLoopCondition", () => {
  test("wraps the loop config under type 'loop'", () => {
    const cfg = { loop_id: "l1", mode: "while" };
    const c = buildLoopCondition(cfg);
    expect(c.type).toBe("loop");
    expect(c.loop_config).toBe(cfg);
  });
});
