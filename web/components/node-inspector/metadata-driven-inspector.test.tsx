import { afterEach, expect, test } from "bun:test";
import { cleanup, fireEvent, render as rtlRender, screen } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import type { Node as FlowNode } from "@xyflow/react";
import type { ReactElement } from "react";
import type { MetadataDrivenNodeType, Provider } from "@/lib/drafts/types";
import { MetadataDrivenInspector } from "./node-types/metadata-driven-inspector";

afterEach(cleanup);

const render = (ui: ReactElement) => {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return rtlRender(<QueryClientProvider client={client}>{ui}</QueryClientProvider>);
};

const providers: Provider[] = [
  {
    name: "openai",
    display_name: "OpenAI",
    description: "OpenAI models",
    logo: "modulex:openai-themed",
    models: [
      {
        id: "gpt-test",
        display_name: "GPT Test",
        description: "Test model",
        provider: "OpenAI",
        provider_id: "openai",
        speed: 5,
        intelligence: 5,
        supports_vision: false,
        max_input_tokens: 128000,
        max_output_tokens: 4096,
        data_freshness: "2026-01",
      },
    ],
  },
];

const definition = {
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
  providers,
} as unknown as MetadataDrivenNodeType;

const node = {
  id: "evaluator-1",
  type: "evaluator",
  position: { x: 0, y: 0 },
  data: {
    nodeType: "evaluator",
    evaluator_config: {
      source: "",
      criteria: [],
      llm: { integration_name: "", provider_id: "", model_id: null },
    },
  },
} as FlowNode;

test("a required llm field renders the shared model picker and commits its model identity", () => {
  const updates: Array<Record<string, unknown>> = [];
  render(
    <MetadataDrivenInspector
      node={node}
      onUpdate={(update) => updates.push(update)}
      disabled={false}
      availableOutputs={[]}
      definition={definition}
      providers={[]}
      inactiveProviders={[]}
    />,
  );

  fireEvent.click(screen.getByRole("combobox", { name: "Provider" }));
  fireEvent.click(screen.getByRole("button", { name: "OpenAI" }));
  const modelPicker = screen.getByRole("combobox", { name: "Model" });
  expect(modelPicker.getAttribute("aria-required")).toBe("true");
  fireEvent.click(modelPicker);
  fireEvent.click(screen.getByRole("button", { name: "GPT Test" }));

  expect(updates).toEqual([
    {
      evaluator_config: {
        source: "",
        criteria: [],
        llm: {
          integration_name: "openai",
          provider_id: "openai",
          model_id: "gpt-test",
        },
      },
    },
  ]);
});
