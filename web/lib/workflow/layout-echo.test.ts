import { describe, expect, test } from "bun:test";
import {
  clearPendingLayoutEcho,
  consumePendingLayoutEcho,
  markPendingLayoutEcho,
} from "./layout-echo";

describe("layout echo suppression", () => {
  test("consumes only the initiating workflow's next layout echo", () => {
    markPendingLayoutEcho("workflow-a");
    expect(consumePendingLayoutEcho("workflow-b", "layout")).toBe(false);
    expect(consumePendingLayoutEcho("workflow-a", "composer")).toBe(false);
    expect(consumePendingLayoutEcho("workflow-a", "layout")).toBe(true);
    expect(consumePendingLayoutEcho("workflow-a", "layout")).toBe(false);
    clearPendingLayoutEcho("workflow-a");
  });
});
