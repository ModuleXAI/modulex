import { afterEach, expect, test } from "bun:test";
import { cleanup, renderHook } from "@testing-library/react";
import type { Edge, Node } from "@xyflow/react";
import type { BuilderDetailsResponse } from "@/lib/drafts/types";
import { useWorkflowValidation } from "./use-workflow-validation";

afterEach(cleanup);

test("a required metadata model blocks a run until the evaluator has a selection", () => {
  const evaluator = {
    id: "judge",
    type: "evaluator",
    position: { x: 100, y: 0 },
    data: {
      nodeType: "evaluator",
      label: "Judge",
      evaluator_config: {
        source: "{{input}}",
        criteria: [{ name: "quality", description: "Quality", weight: 1 }],
        llm: { integration_name: "", provider_id: "", model_id: null },
      },
    },
  } as Node;
  const nodesRef = {
    current: [
      { id: "__start__", type: "start", position: { x: 0, y: 0 }, data: { nodeType: "start" } } as Node,
      evaluator,
    ],
  };
  const edgesRef = {
    current: [{ id: "start-judge", source: "__start__", target: "judge" } as Edge],
  };
  const builderDetails = {
    node_types: {
      evaluator: {
        label: "Evaluator",
        description: "Score against criteria",
        default_schema: {
          nodeType: "evaluator",
          evaluator_config: {
            source: "",
            criteria: [],
            llm: { integration_name: "", provider_id: "", model_id: null },
          },
        },
        field_specs: {
          llm: { input: "llm", value_type: "object", required: true },
        },
      },
    },
  } as unknown as BuilderDetailsResponse;

  const { result, rerender } = renderHook(() => useWorkflowValidation({
    nodesRef,
    edgesRef,
    hasCredentialForIntegration: () => true,
    builderDetails,
    isRunning: false,
    isInitializingRef: { current: false },
  }));

  expect(result.current.validateWorkflow().errors).toContainEqual(expect.objectContaining({
    nodeId: "judge",
    field: "llm",
    message: "Model not selected",
  }));

  nodesRef.current = nodesRef.current.map((node) => node.id === "judge" ? {
    ...node,
    data: {
      ...node.data,
      evaluator_config: {
        ...(node.data.evaluator_config as Record<string, unknown>),
        llm: { integration_name: "openai", provider_id: "openai", model_id: "gpt-test" },
      },
    },
  } : node);
  rerender();

  expect(result.current.validateWorkflow().errors).not.toContainEqual(expect.objectContaining({
    nodeId: "judge",
    field: "llm",
  }));
});
