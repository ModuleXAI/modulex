import { describe, expect, test } from "bun:test";
import {
  executesInWorkflow,
  isConnectableNodeType,
  isTriggerNodeType,
  nodeHandles,
} from "./node-capabilities";

describe("new node graph capabilities", () => {
  test("all trigger types are source-only and non-executing", () => {
    for (const type of ["manual_trigger", "schedule_trigger", "webhook_trigger", "api_trigger"]) {
      expect(isTriggerNodeType(type)).toBe(true);
      expect(nodeHandles(type)).toEqual({ target: false, source: true });
      expect(executesInWorkflow(type)).toBe(false);
    }
  });

  test("note is an inert annotation and response is terminal", () => {
    expect(nodeHandles("note")).toEqual({ target: false, source: false });
    expect(isConnectableNodeType("note")).toBe(false);
    expect(executesInWorkflow("note")).toBe(false);
    expect(nodeHandles("response")).toEqual({ target: true, source: false });
  });

  test("served capabilities override an otherwise ordinary type", () => {
    expect(nodeHandles("future", { category: "trigger" })).toEqual({ target: false, source: true });
    expect(nodeHandles("future", { connectable: false })).toEqual({ target: false, source: false });
    expect(nodeHandles("future", { terminal: true })).toEqual({ target: true, source: false });
  });
});
