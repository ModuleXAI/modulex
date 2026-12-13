import { describe, expect, test } from "bun:test";
import { diagnosticsFromPayload, toValidationErrors } from "./container-diagnostics";

describe("container diagnostics", () => {
  test("presents a break edge as advice instead of failure", () => {
    expect(
      toValidationErrors([
        {
          severity: "warning",
          code: "container.break_edge",
          message: "This edge exits the container early.",
          node_id: "loop",
        },
      ]),
    ).toEqual([
      expect.objectContaining({
        nodeId: "loop",
        code: "container.break_edge",
        severity: "advice",
      }),
    ]);
  });

  test("keeps invalid membership diagnostics as errors", () => {
    expect(
      toValidationErrors([
        {
          severity: "error",
          code: "container.unknown_parent",
          message: "The parent does not exist.",
          node_id: "child",
        },
      ])[0],
    ).toMatchObject({ severity: "error", nodeId: "child" });
  });

  test("extracts compile problems and warnings without inventing diagnostics", () => {
    expect(diagnosticsFromPayload({
      problems: [{ severity: "error", code: "container.empty", message: "Empty", node_id: "loop" }],
      warnings: [{ severity: "warning", code: "container.legacy_body", message: "Legacy", node_id: "loop" }],
    }).map((diagnostic) => diagnostic.code)).toEqual([
      "container.empty",
      "container.legacy_body",
    ]);
    expect(diagnosticsFromPayload({ message: "not diagnostics" })).toEqual([]);
  });
});
