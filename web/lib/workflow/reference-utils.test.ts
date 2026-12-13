import { describe, expect, test } from "bun:test";
import { getAvailableOutputsForNode } from "./reference-utils";

const builderDetails = {
  node_types: {
    evaluator: {
      output_schema: {
        type: "object",
        properties: {
          scores: { type: "object", description: "One score per criterion" },
          overall: { type: "number" },
        },
      },
    },
    note: { output_schema: null },
  },
} as any;

describe("metadata-driven output references", () => {
  test("adds evaluator criterion paths and overall", () => {
    const nodes = [
      {
        id: "judge",
        type: "evaluator",
        data: {
          nodeType: "evaluator",
          label: "Judge",
          evaluator_config: { criteria: [{ name: "relevance" }, { name: "clarity" }] },
        },
      },
      { id: "next", type: "if_else", data: { nodeType: "if_else" } },
    ] as any;
    const outputs = getAvailableOutputsForNode(
      "next",
      nodes,
      [{ id: "e", source: "judge", target: "next" }] as any,
      builderDetails,
    );

    expect(outputs[0].paths.map((path) => path.fullReference)).toContain("{{judge.overall}}");
    expect(outputs[0].paths.map((path) => path.fullReference)).toContain("{{judge.scores.relevance}}");
    expect(outputs[0].paths.map((path) => path.fullReference)).toContain("{{judge.scores.clarity}}");
  });

  test("never exposes a note as a reference even if a legacy edge points from it", () => {
    const nodes = [
      { id: "note", type: "note", data: { nodeType: "note", label: "Do not expose" } },
      { id: "next", type: "wait", data: { nodeType: "wait" } },
    ] as any;
    expect(
      getAvailableOutputsForNode(
        "next",
        nodes,
        [{ id: "e", source: "note", target: "next" }] as any,
        builderDetails,
      ),
    ).toEqual([]);
  });
});
